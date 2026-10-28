# Meta Model API: the parts Bench Witness uses (distilled from dev.meta.ai/docs, read 2026-10-27)

Base URL `https://api.meta.ai/v1`, OpenAI-compatible (`openai` Python SDK with `base_url` + `api_key=MODEL_API_KEY`).
Endpoints used: `POST /v1/responses` (Responses API), `POST /v1/files`, `POST /v1/asr/transcribe`.
Rate limits per team: wonder/spark 3000 RPM, 4M TPM; sam-3.1 3000 RPM.
Full pages, when a detail below is not enough: https://dev.meta.ai/docs/sam/overview, /docs/sam/segmenting, /docs/sam/reading-segmentation, /docs/sam/client-libraries, /docs/video-understanding, /docs/file-handling, /docs/structured-output, /docs/speech-to-text, /docs/pricing-rate-limits.

## Pricing (USD per 1M tokens unless stated)
| Model | Input | Cached input | Output | Notes |
|---|---|---|---|---|
| `muse-wonder-1.0` | 4.00 | 0.20 | 20.00 | preview; 1,048,576 ctx; reasoning effort minimal..max |
| `muse-spark-1.3` | 1.25 | 0.15 | 4.25 | audio input degraded in 1.3 (use Voice Transcribe) |
| `sam-3.1` | $2.50 per 1,000 images; $0.20 per 1,000 video frames, min 50 frames per video request | | | `usage.video_frames_processed` reports billed frames |
| `muse-voice-transcribe-1.0` | $0.18 per hour of audio | | | |
Budget rule for this project: $15 probe, $90 ablation cap, $30 live demo, $15 reserve. Log every call (tokens, $).

## Files API
`client.files.create(file=open(path,"rb"), purpose="user_data")` returns `id` like `file-842549258569145`; upload is synchronous. Limit 1 GiB per file; team storage 100 GiB; files do not expire, so delete with `client.files.delete(id)` when done. Inline alternative: `input_video` with `video_url` as a `data:` base64 URL, up to 50 MB.
MP4 should be faststart: `ffmpeg -i in.mp4 -c copy -movflags +faststart out.mp4`.

## SAM 3.1 (segmentation and tracking)
Request: Responses API, `model="sam-3.1"`, one user message with an `input_text` prompt and ONE media part (`input_image` with `image_url`, or `input_video` with `video_url` or `file_id`). Video containers: MP4 or MOV (H.264/H.265/MPEG-4). Use `stream=True` and read `response.output_text.delta` events until `response.completed`.
Optional `metadata`: `{"mask_encoding": "one_bit"}` (smallest masks), `{"include_confidence": "true"}` (adds `c=` fields), `{"propagation_direction": "forward"|"backward"|"both"}` (box/point prompts in video only).

Prompting rules: ONE concept per request, short concrete noun phrase ("red tube", "gloved hand", "black cup"). No lists, no commands, no negation, no spatial phrases. Attributes narrow ("red square" vs "square"). Zero matches = empty `output_text`, not an error. To segment N object types, send N requests (each video request is billed separately, min 50 frames).
Box/point prompts: `input_text` in the token grammar, e.g. `<0f>1<|box;x1=444;y1=626;x2=675;y2=849;w=1800;h=1200|>,2<|point;x=1430;y=700;w=1800;h=1200|>-<|point;x=1300;y=450;w=1800;h=1200|>`. Build with `meta_sam_parser.build_object_prompt(size=(w,h), objects=[PromptObject(id=1, prompts=[FramePrompt(frame=30, box=PromptBox(l,t,r,b))])])`. You choose the ids; the response reports under your ids. `w`/`h` must be the media's displayed pixel size. Max 16 objects.

Output grammar (one line per emitted frame, each line one delta event; frames with no visible object emit no line; frame indices may skip; concept prompts come in ascending frame order):
```
<Nf>id<|box;x1=..;y1=..;x2=..;y2=..;w=W;h=H[;c=0.96]|><|mask;x=0;y=0[;c=..];data=H,W,~<base85>|>,id<|box;..|><|mask;..|>
```
`id` is a stable per-object id within one response (track by id, not by position; ids are sparse, not dense). Box corners are inclusive source pixels. Mask `data=H,W,` is height-first; `~` lossless, `!` one_bit; payload is base85.
Identity holds while the object stays in frame; do not rely on it across exit/re-entry or very long clips.

Python parser (installed, zero deps): `meta_sam_parser`.
```python
from meta_sam_parser import parse_responses_stream, video_segmentation_format, decode_mask_to_raster
# events = async iterable of Responses stream events (openai AsyncOpenAI: `async with client.responses.stream(...) as s: async for ev in s`)
parsed = parse_responses_stream(events, video_segmentation_format())
result = await parsed.final_result          # VideoSegmentationResult: .records, .outcome, .raw_output, .diagnostics, .media
for r in result.records:                    # SegmentationBoxRecord(kind="box", object_id, frame.frame_index, left, top, right, bottom [half-open], confidence)
    ...                                     # SegmentationMaskRecord(kind="mask", object_id, frame, mask, bounds); decode_mask_to_raster(r.mask) -> bytes of 0/1, row-major H*W
```
Image: `image_segmentation_format()`. The parser is single-consumer: iterate once, then read `final_result`. Keep `raw_output` on disk so reruns never call the API twice.
Hand-parsing is fine too (grammar above); a regex on `<\|box;([^|]*)\|>` with key=value fields works for boxes.

## Muse Wonder / Spark with video (the judge)
Upload the mp4 (Files API, `purpose="user_data"`), then Responses API:
```python
client.responses.create(model="muse-wonder-1.0", reasoning={"effort": "medium"}, max_output_tokens=8000,
  input=[{"type":"message","role":"user","content":[
     {"type":"input_text","text": PROMPT},
     {"type":"input_file","file_id": up.id}]}])
```
`input_video` with `video_url` (public or data URL) also works. Video understanding is mp4 only. A video part also carries embedded audio (Spark 1.3 audio quality degraded; prefer Voice Transcribe). PDFs: `input_file` too (text from first 100 pages, images from first 50). Chain turns with `previous_response_id`.
Structured output: Responses API uses `text={"format": {"type": "json_schema", "name": "Verdict", "schema": {...}}}`; Chat Completions uses `response_format={"type":"json_schema","json_schema":{"name":..,"schema":..}}`. Decoding is constrained to the schema. No recursive schemas; depth <= 10. Reasoning shares the output budget: set `max_output_tokens` >= 4000 or JSON can come back truncated with `finish_reason: length`.
`response.usage.input_tokens`, `.output_tokens`, `.input_tokens_details.cached_tokens`, `.output_tokens_details.reasoning_tokens`. Cost per call is NOT published per video second: measure with `scripts/price_probe.py` and log it.

## Muse Voice Transcribe (optional second evidence channel)
`POST https://api.meta.ai/v1/asr/transcribe`, multipart: an audio file part plus a JSON `request` part, e.g. `{"mode":"ENDPOINTING","languageBias":["English"],"keywords":["tube","stock","mix","invert","tip","waste","mil","step","red","orange","yellow","green"]}`. Response (non-streamed) has a `turns` array; each turn has a transcript and turn-level timestamps (ms). Modes: PUSH_TO_TALK (default, one turn), ENDPOINTING (turn per utterance), DIARIZATION (speaker labels). No word-level timestamps. Extract audio first: `ffmpeg -i video.mp4 -vn -ac 1 -ar 16000 audio.wav`.
