"""Benchmark the load API against the legacy loaders in Houdini.

Loads, lists, updates and removes containers of a few loaders with:
- legacy: the loader of a git ref (default 'origin/develop'), called the
    way the loader tool and scene inventory of ayon-core develop do.
- new: the load plugin of this checkout via 'LoadContext'.

Both load the same published representation and update it to another
version, see CASES. Each side first loads, updates and removes one
container, so the server resolves of the loader HDAs are cached for both.
"loader only" updates get the representation context, "with queries"
updates query the server for it like the scene inventory does.

WARNING: Clears the current scene.

Run with hython, with the ayon-core client of the load API branch and its
python dependencies:

    hython tests/client/ayon_houdini/benchmark_load_api.py
        --ayon-core <ayon-core>/client
        --site-packages <ayon-core>/.venv/Lib/site-packages
        --project <project name> --count 100

Needs AYON_SERVER_URL, AYON_API_KEY, AYON_BUNDLE_NAME, AYON_FOLDER_PATH and
AYON_TASK_NAME in the environment.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import tempfile
import time

import hou

from check_load_api import REPO_ROOT, get_contexts, setup

# Load plugin, its file, folder path, product name, representation name
CASES = [
    (
        "AbcLoader",
        "load_alembic.py",
        "/apps/maya",
        "pointcacheMain",
        "abc",
    ),
    (
        "USDReferenceLoader",
        "load_usd_reference.py",
        "/apps/maya",
        "usdMain",
        "usd",
    ),
    (
        "FilePathLoader",
        "load_filepath.py",
        "/apps/houdini",
        "pointcacheCacheNodeTest",
        "bgeo.sc",
    ),
]


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--ayon-core", required=True)
    parser.add_argument("--site-packages", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--legacy-ref", default="origin/develop")
    return parser.parse_args()


class Timings:
    def __init__(self):
        self.rows = []

    def measure(self, case, label, func):
        start = time.perf_counter()
        result = func()
        seconds = time.perf_counter() - start
        self.rows.append((case, label, seconds))
        print(f"{case} {label}: {seconds:.3f}s", flush=True)
        return result


def write_legacy_loaders(directory, ref):
    for _, filename, *_ in CASES:
        content = subprocess.check_output([
            "git", "-C", REPO_ROOT, "show",
            f"{ref}:client/ayon_houdini/plugins/load/{filename}",
        ])
        with open(os.path.join(directory, filename), "wb") as stream:
            stream.write(content)


def count_containers(host):
    return len(list(host.get_containers()))


def benchmark_legacy(timings, host, legacy_cls, contexts, count):
    from ayon_core.pipeline.load import (
        load_with_repre_context,
        remove_container,
        update_container,
    )
    from ayon_houdini.api.pipeline import ls

    case = legacy_cls.__name__
    old_context = contexts[0].to_legacy_dict()
    new_context = contexts[-1].to_legacy_dict()
    new_version = contexts[-1].version_entity["version"]

    hou.hipFile.clear(suppress_save_prompt=True)
    load_with_repre_context(legacy_cls, old_context)
    record = next(iter(ls()))
    legacy_cls().update(record, new_context)
    legacy_cls().remove(record)

    hou.hipFile.clear(suppress_save_prompt=True)
    timings.measure(case, f"legacy load {count}", lambda: [
        load_with_repre_context(legacy_cls, old_context)
        for _ in range(count)
    ])
    assert count_containers(host) == count
    # Records of 'ls' as develop's 'HoudiniHost.get_containers' listed them
    records = timings.measure(
        case, f"list {count} (host.get_containers)", lambda: list(ls())
    )
    timings.measure(case, f"legacy update {count} (loader only)", lambda: [
        legacy_cls().update(record, new_context) for record in records
    ])
    timings.measure(case, f"legacy remove {count} (loader only)", lambda: [
        legacy_cls().remove(record) for record in records
    ])
    assert count_containers(host) == 0

    hou.hipFile.clear(suppress_save_prompt=True)
    for _ in range(count):
        load_with_repre_context(legacy_cls, old_context)
    records = list(ls())
    timings.measure(
        case,
        f"legacy update {count} (update_container, with queries)",
        lambda: [
            update_container(record, new_version) for record in records
        ],
    )
    records = list(ls())
    timings.measure(
        case,
        f"legacy remove {count} (remove_container, as scene inventory)",
        lambda: [remove_container(record) for record in records],
    )
    assert count_containers(host) == 0


def benchmark_new(timings, host, load_context, identifier, contexts, count):
    from ayon_core.pipeline.load import LoadItem

    case = identifier
    old_context, new_context = contexts[0], contexts[-1]
    new_version = new_context.version_entity["version"]

    def collect():
        load_context.reset_containers()
        return list(load_context.get_containers().values())

    hou.hipFile.clear(suppress_save_prompt=True)
    result = load_context.load_representations(identifier, [old_context])
    load_context.change_representations(
        [(result.containers[0], new_context)]
    )
    load_context.remove_containers(collect())

    hou.hipFile.clear(suppress_save_prompt=True)
    result = timings.measure(case, f"new load {count}", lambda: (
        load_context.load_representations(
            identifier, [LoadItem(old_context) for _ in range(count)]
        )
    ))
    assert result.success, result.errors[0].traceback
    assert count_containers(host) == count

    hou.undos.performUndo()
    undone = count_containers(host)
    hou.undos.performRedo()
    assert count_containers(host) == count
    print(f"{case} one undo after new load leaves {undone} containers")

    containers = timings.measure(
        case, f"new list {count} (LoadContext)", collect
    )
    assert len(containers) == count
    result = timings.measure(
        case,
        f"new update {count} (loader only)",
        lambda: load_context.change_representations(
            [(container, new_context) for container in containers]
        ),
    )
    assert result.success, result.errors[0].traceback
    containers = collect()
    result = timings.measure(
        case,
        f"new remove {count} (LoadContext)",
        lambda: load_context.remove_containers(containers),
    )
    assert result.success, result.errors[0].traceback
    assert count_containers(host) == 0

    hou.hipFile.clear(suppress_save_prompt=True)
    load_context.load_representations(
        identifier, [LoadItem(old_context) for _ in range(count)]
    )
    containers = collect()
    result = timings.measure(
        case,
        f"new update {count} (update_containers, with queries)",
        lambda: load_context.update_containers(containers, new_version),
    )
    assert result.success, result.errors[0].traceback
    load_context.remove_containers(collect())
    assert count_containers(host) == 0


def main():
    args = parse_args()
    host = setup(args)

    from ayon_core.pipeline import (
        deregister_loader_plugin_path,
        register_loader_plugin_path,
    )
    from ayon_core.pipeline.load import (
        LoadContext,
        discover_loader_plugins,
    )
    from ayon_core.pipeline.load.plugins import LegacyLoadPlugin

    legacy_dir = tempfile.mkdtemp(prefix="ayon_load_bench_")
    write_legacy_loaders(legacy_dir, args.legacy_ref)

    load_context = LoadContext(host)
    contexts_by_identifier = {
        identifier: get_contexts(
            load_context, folder_path, product_name, repre_name
        )
        for identifier, _, folder_path, product_name, repre_name in CASES
    }
    count = args.count
    timings = Timings()

    # --- Legacy loaders, as ayon-core develop calls them
    register_loader_plugin_path(legacy_dir)
    legacy_by_name = {
        plugin.__name__: plugin for plugin in discover_loader_plugins()
    }
    for identifier, contexts in contexts_by_identifier.items():
        benchmark_legacy(
            timings, host, legacy_by_name[identifier], contexts, count
        )
    deregister_loader_plugin_path(legacy_dir)

    # --- New load plugins through LoadContext
    load_context = LoadContext(host)
    for identifier, contexts in contexts_by_identifier.items():
        plugin = load_context.get_plugin(identifier)
        assert not isinstance(plugin, LegacyLoadPlugin), plugin
        benchmark_new(
            timings, host, load_context, identifier, contexts, count
        )

    print()
    print(f"Houdini {hou.applicationVersionString()}, {count} containers")
    for case, label, seconds in timings.rows:
        print(f"  {seconds:8.3f}s  {case:<20} {label}")


if __name__ == "__main__":
    main()
