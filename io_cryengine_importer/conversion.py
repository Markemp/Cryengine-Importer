"""Convert models with Cryengine Converter during an import, with Blender's progress
indicator and the outcome in the import report."""

import os

import bpy

from . import converter as cry_converter


def convert_models(todo, basedir, converter, report, minimum=cry_converter.MINIMUM_VERSION, arguments=()):
    """Convert todo (source paths), in runs of converter.CONVERT_BATCH, with arguments added. Without a converter, one
    warning says how many need it. Failures are one warning; they import with
    their old .usda, or not at all if they have none."""
    if not todo:
        return
    if not converter:
        report.add_warning(f"{len(todo)} models need converting (no .usda, or one from an older converter); "
                           f"set up Cryengine Converter {'.'.join(map(str, minimum))} "
                           f"or newer in the add-on preferences to convert them on import")
        return
    window_manager = bpy.context.window_manager
    window_manager.progress_begin(0, len(todo))
    try:
        converted, failed = cry_converter.run_converter(converter, todo, basedir, progress=window_manager.progress_update,
                                                       arguments=arguments)
    except OSError as e:
        report.add_warning(f"Cryengine Converter could not be started: {e}")
        return
    finally:
        window_manager.progress_end()
    print(f"Converted {len(converted)} of {len(todo)} models")
    if failed:
        listed = ", ".join(os.path.relpath(path, basedir) for path in failed[:10])
        more = f" and {len(failed) - 10} more" if len(failed) > 10 else ""
        report.add_warning(f"Cryengine Converter could not convert {len(failed)} model"
                           f"{'s' if len(failed) != 1 else ''}: {listed}{more}")
