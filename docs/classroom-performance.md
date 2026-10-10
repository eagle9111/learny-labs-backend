# Classroom response speed and visual PDF search

Ordinary classroom streams use `CLASSROOM_THINKING_BUDGET=0` by default. Simulation
generation retains the configured reasoning budget; explicit calculations still
run through the formal solver. Prompt hydration reads cached page observations
and document inventories only, so a cold PDF cannot delay an unrelated reply.
The model fallback deadline waits for actual text or tool calls, rather than an
empty initial stream frame.

For a PDF question, call `read_project_document` with `query` and omit
`start_page`. Uploads prepare a visual navigation map in the background: six
numbered page thumbnails per contact sheet, with at most two map requests in
parallel. The map covers every physical page, including the middle and end.
A semantic selector chooses up to three candidate pages; original pages are
then read through Qwen Vision, with up to two candidate reads in parallel.
Explicit page requests continue to honor `start_page` and the current cursor.

Maps are navigation hints. Only detailed original-page observations support
answers. Small details can be absent from thumbnails, so no candidate means
“could not locate it yet,” not proof that the topic is absent. Failed searches
leave the study cursor unchanged. Neither navigation nor page reading uses
native PDF text extraction or OCR.

Validated maps and contact sheets expire after seven days. Query selections,
page observations and detailed vision descriptions expire after one day.
Keys include the document content or identity/version and vision model.
Concurrent map builds and repeated identical searches share one in-flight
task per worker. Redis shares completed results across workers, with bounded
memory fallback when unavailable. Failed and incomplete maps are not cached.

`QWEN_VISION_FALLBACK_MODELS=qwen-vl-max` supplies an alternate visual model
after a failed, empty or truncated primary read. All models receive the image;
there is no text-only fallback. Vision requests use a 20-second read timeout.

Restart the backend to apply these changes. Existing PDFs build their map on
their first search; newly uploaded PDFs prepare it in the background. A cold
search therefore still takes longer and incurs initial visual indexing cost.
Live latency and provider costs must be measured after restart; the automated
tests verify retrieval, caching and fallback behavior without live API calls.
