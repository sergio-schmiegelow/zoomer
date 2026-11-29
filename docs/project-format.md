# File formats

## Project (`.zmr`)

A JSON document. Images are stored by path and are loaded into
`zoomer.backend.ImageClass` objects when the project is opened. Saving writes
image paths relative to the project file's folder, using forward slashes.
Existing projects with absolute image paths can still be opened. On Windows,
images on a different drive are saved with absolute paths because relative
paths cannot cross drives.

```json
{
  "project_name": "Leaf",
  "video_data": {
    "size": [1920, 1080],
    "FPS": 30,
    "pause_before": 2,
    "duration": 10,
    "pause_after": 2,
    "interpolation_method": "log",
    "format": "avi"
  },
  "images_data": [
    {
      "image": "leaf_images/leaf_1.jpg",
      "frame": [[120.0, 80.0], [1080.0, 620.0]],
      "prev_points": null,
      "next_points": [[300.0, 200.0], [500.0, 220.0], [420.0, 400.0]],
      "alpha_range": [0.2, 0.8]
    }
  ]
}
```

| Key | Meaning |
| --- | --- |
| `project_name` | Name shown in the window title |
| `video_data.size` | Output `[width, height]` in pixels |
| `video_data.FPS` | Frames per second |
| `video_data.pause_before` | Seconds to hold the first zoom frame (default `0`) |
| `video_data.duration` | Zooming duration in seconds (existing projects retain this value) |
| `video_data.pause_after` | Seconds to hold the last zoom frame (default `0`) |
| `video_data.interpolation_method` | Ignored for now: interpolation is always logarithmic |
| `video_data.format` | Output container extension, selected from formats probed by the active OpenCV installation (default `"avi"`) |
| `images_data[].image` | Image path |
| `images_data[].frame` | `[[x0, y0], [x1, y1]]` crop in image pixels, with the video aspect ratio |
| `images_data[].next_points` | Three or four `[x, y]` markers matched with the next image; `null` on the last image |
| `images_data[].prev_points` | Three or four markers matched with the previous image; `null` on the first image |
| `images_data[].alpha_range` | Optional `[start, end]` in `0..1` (default `[0.0, 1.0]`) stored on the first image of a pair |

Move the project file together with its images, preserving their relative
locations. Saving under a different name or in a different folder recalculates
the image paths; images themselves are not copied.

For each pair, the first image's `next_points` and the second image's
`prev_points` must have the same count. Each pair can independently use three
points (affine) or four points (homography). Existing three-point projects
remain supported. An image between two pairs can have different counts in
its `prev_points` and `next_points`. Projects with mismatched counts within a
pair are rejected on load or save.

Each duration is converted separately to a whole number of frames by
truncating `FPS * seconds`. Preview and export include the two pauses.

## Application config (`zoomer.cfg`)

```json
{
  "frame_crosshair": true,
  "marker_thickness": 2,
  "auto_alpha_range": true,
  "correlation_threshold": 0.2,
  "auto_open_last_project": false,
  "last_project": ""
}
```

| Key | Default | Meaning |
| --- | --- | --- |
| `frame_crosshair` | `true` | Draw the frame centre crosshair in the editors |
| `marker_thickness` | `2` | Colored alignment-cross stroke and each outline edge, in pixels (clamped to `1..10`) |
| `auto_alpha_range` | `true` | Automatically set the alpha range to the largest recommended (green) range |
| `correlation_threshold` | `0.2` | Minimum image correlation (`0.0..1.0`) for accepting auto-alignment results |
| `auto_open_last_project` | `false` | Reopen `last_project` on start |
| `last_project` | `""` | Absolute path of the most recently opened or saved project |

Missing keys fall back to the defaults; an unreadable file is ignored.

## Recovery (`autosave.zmr`)

`autosave.zmr` uses the same JSON project structure as a named `.zmr` file.
Its image paths are relative to the autosave's folder, which can differ from
the named project's folder.
It is atomically replaced after each project change and is offered for
recovery on the next launch. Explicit Save and Save As write the named project
file separately; Save does not rename or remove the recovery file.
