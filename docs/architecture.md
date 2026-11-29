# Architecture

```
src/zoomer/
    backend.py   no Qt dependency: numeric and I/O code
    widgets.py   Qt widgets with no knowledge of project files
    gui.py       MainApp: owns the project data and wires everything together
```

Dependencies only point downwards: `gui` imports `widgets` and `backend`;
`widgets` imports nothing from the package (it only duck-types the image
objects it is given); `backend` imports neither.

## backend

| Item | Role |
| --- | --- |
| `ImageClass` | Image file wrapper: OpenCV pixels plus a cache slot for the Qt image |
| `load_project` / `save_project` | Read and write `.zmr` files; image paths are relative to the file when possible, and saving does not mutate the input |
| `create_blended_frame` | Renders the cross-fade of image `index` and `index + 1` for a `size_alpha` and `blend_alpha` |
| `auto_align_images` | Crops both frames, matches SIFT features and stores three or four matches as the pair's markers |
| `get_blend_alpha_range` / `get_pair_blend_alpha_range` | Scan `size_alpha` and return a mask of where both images fill the video frame (the recommended alpha range) |
| `calculate_pair_correlation` | Correlation of the two transformed images at the centre of the valid alpha range (0.5 if none); used to accept or reject auto-alignment |
| `VideoGenerator.get_zoom_on_position` | Zoom of a frame relative to the first one, interpolated in log space |
| `get_supported_video_formats` | Probes common container/FourCC candidates by writing a temporary frame, returning only formats supported by the installed OpenCV build |
| `VideoGenerator` | `perform_video_calculations()` computes the cumulative zoom and per-frame positions; writer methods encode using the selected `video_data.format` |

Helpers prefixed with an underscore (affine and homography transforms, marker
interpolation, zoom computation) are internal.

Zoom chain: for each pair the zoom ratio is the mean pairwise marker distance
of the second image's `prev_points` divided by that of the first image's
`next_points`, both mapped to video coordinates. The cumulative zoom must be
consistently non-decreasing or non-increasing; otherwise
`perform_video_calculations()` returns an error message. Frames are linearly
spaced in `log(zoom)` for either direction.

## widgets

| Widget | Role |
| --- | --- |
| `ImageFilesOrganizer` | Image list with drag and drop, add and delete; emits `image_files_changed` |
| `PreviewArea` | Tabs: input image, fusion preview, video preview |
| `VideoPreviewWidget` | Scrubber, transport buttons, zoom label and playback timer limited to the project FPS |
| `ImageFusionEditor` | Hosts two `ImageMarkersEditor`s plus the sliders, the recommended-range bar with its Auto checkbox and the alignment banner; emits edit requests |
| `RecommendedRangeBar` | Green/gray boxes showing where both images fill the video frame |
| `ImageMarkersEditor` | Zoomable canvas with the draggable frame and markers; the marker outline pulses once per second |
| `FusionStepSlider`, `AlphaRangeSlider` | Painted sliders sharing one horizontal grid |
| `VideoSettingsWidget` | Shared output format, video size, frame rate, pauses and duration controls |
| `VideoSettingsDialog` / `NewProjectDialog` | Embed `VideoSettingsWidget` for editing or project creation |

Widgets are decoupled from the data: they emit signals (`image_edited`,
`alpha_range_edited`, `fusion_preview_requested`, ...) and `MainApp` applies
the change.

## gui.MainApp

`MainApp` owns two dictionaries:

- `proj_data`: the project (same shape as the `.zmr` file). Names that point
  into it use the `proj_` prefix (`proj_image_entries`, `proj_filename`).
- `cfg_data`: application preferences, persisted to `zoomer.cfg`. Related
  names use the `cfg_` prefix.

Every project modification goes through `save_autosave()`, which atomically
writes `autosave.zmr` beside the application config and schedules a 200 ms
debounced `_refresh_video_preview()`. The named `proj_filename` is written
only by Save, Save As, or Ctrl+S.

`_project_modified` tracks edits since the last named save and adds `*` to
the window title. `closeEvent()` offers Save, Discard, or Cancel when dirty.
Discard removes the recovery snapshot; Cancel rejects the close event. A
recovered autosave starts dirty because it has no named project path yet.
Initial organizer population is not considered an edit; real file-list
changes, settings changes, marker/frame edits, alignment, undo and redo mark
the project dirty.

At startup, an existing recovery file is offered to the user before the last
named project is auto-opened. A recovered project has no active named path;
Save routes to Save As until the user chooses one. To detect an unchanged
recovery file, image paths in both files are resolved relative to their own
folders before comparing the project data.

Opening, auto-opening and recovering projects use `_ProjectLoadJob` to load
the project and images off the GUI thread. A modal loading banner uses the
same animated spinner as alignment until the worker finishes.

### History

`_record_history()` pushes a snapshot onto a 10-entry deque before each edit
and clears the redo stack. Edits that arrive in a burst (a marker drag) are
coalesced into one entry by a 600 ms timer. Snapshots hold image **paths**, not
`ImageClass` objects. On undo/redo, objects still present in the current
project are reused; missing ones are recreated from the path. If a file has
vanished, the operation is aborted and the stacks are left unchanged.

### Background alignment

SIFT matching can take seconds, so `_AlignmentJob` (a `QThread`) works on
shallow copies of the two entries. The live project changes only if the job
succeeds, was not interrupted and the entries still exist. Interrupting hides
the banner; because OpenCV cannot be stopped mid-call, the thread finishes
quietly and its result is discarded. The job also computes the pair
correlation; if it is below `cfg_data["correlation_threshold"]` the result is
dropped and a warning box is shown.

### Recommended alpha range

`MainApp._update_recommended_alpha_range()` computes the mask for the current
pair when a pair is shown and after marker or frame edits, and passes it to
`ImageFusionEditor.set_recommended_alpha_range()`. With Auto enabled (the
`auto_alpha_range` option, mirrored by the editor checkbox) the editor sets
the slider to the largest contiguous valid range, or `0..100%`.

### Video export

The preview creates and retains one `VideoGenerator` for the live `proj_data`.
After the user chooses an output filename, `MainApp` updates that generator's
filename, recalculates frame positions, and starts `_VideoExportJob` on a
`QThread`. The job uses the separated generator methods to open the writer,
generate each frame by position, save it, and close the writer in `finally`.

The worker puts completed frames in a thread-safe deque. A GUI-thread timer
drains the deque, updates the Video preview canvas and progress label, and
keeps Qt widget access on the main thread. The Interrupt button sets an event
checked between frames, so the current frame completes before the writer is
closed. While exporting, project-editing menus and widgets are disabled, as
are preview transport controls. Completion restores them and re-enables the
video scrubber for manual seeking.

## Shared video settings

`VideoSettingsWidget` owns the video-format, size, frame-rate, pauses,
and zooming-duration controls. `VideoSettingsDialog` embeds it
for edits; `NewProjectDialog` embeds the same widget alongside the project-name
field.
The detected output-format list is cached for the process lifetime because
OpenCV does not expose a complete container-format enumeration API.

### Start-up

`main()` reads the config (`--config` or `./zoomer.cfg`), builds `MainApp`,
and either loads the last project or shows the *New project* dialog.
