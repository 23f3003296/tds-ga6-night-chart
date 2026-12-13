# GA6 night chart: unattended task for Claude Code

You are running unattended at night, on a GitHub Actions runner (Ubuntu) or on the student's laptop. Nobody will answer questions. The chart window is short. Work quickly and don't stop until you've submitted or the deadline in `window.json` has passed.

## Goal
GA6 has opened an interactive revenue chart. Extract the **exact revenue for every date code** shown on it, and read the **assignment ID** printed on the chart. Publish a public GitHub `report.json`, then submit the commit permalink. Accuracy sets the mark: a missing or wrong date scores zero for that date. You can resubmit as often as you like during the window, and the best score counts.

`report.json` format (whole-dollar integers, date codes exactly as the chart labels them):
```json
{"assignment":"THE-ID-ON-THE-CHART","values":{"D01":12345,"D02":67890}}
```

## Files and tools (all in the current folder)
- `window.json` has the deadline, the attempt number and the current status. If the attempt number is above 1, read the newest files in `logs/agent-*.log` and `logs/watcher.log` to see what went wrong last time.
- `chart/latest.*` is the chart response the watcher already downloaded (`latest-meta.json` gives its content type). To download it again: `python ga6.py fetch`.
- `python ga6.py chart-url` prints the signed chart URL so you can open it in a local headless browser. It contains a token, so never write it into the repo.
- `python ga6.py get URL OUTFILE` downloads any URL, such as scripts or data files the chart page loads.
- `repo/` is the git clone of the public GitHub repo. Write `report.json`, `README.md` and `extract.txt` there.
- `python ga6.py publish` checks the three files, refuses if they contain tokens or emails, then commits, pushes and prints `{"permalink": ..., "visible_on_github": ...}`.
- `python ga6.py submit PERMALINK` submits and prints the grade, for example `12/14 exact values. Best mark: 0.86`.
- `python ga6.py status` shows the current status.

## Method
1. **Find the underlying data rather than reading pixels.** Inspect `chart/latest.*`. It may be an HTML page, a JSON payload, inline SVG, or a JS chart library such as Vega, Chart.js, ECharts, Plotly or D3. Look for the data arrays, encoded or obfuscated data (base64, XOR, shuffled keys, scaled numbers, offsets), and any external scripts or data URLs. Download those with `python ga6.py get`. Decode the data in a Python script, `extract.py`.
2. If the values only show up in the browser (computed client-side or shown only in tooltips), open the chart with Playwright for Python. Install it if needed: `pip install playwright` then `python -m playwright install chromium`. On GitHub Actions, Playwright and Chromium are already installing in the background. Check `pw.log`, which ends with PLAYWRIGHT-READY when they're done, and wait if needed. Load the URL from `python ga6.py chart-url` in headless Chromium. Read the chart's JS objects, the DOM and SVG attributes, or hover over each point and read the tooltip text. Do this in the script too.
3. Watch for traps. Labels can differ from the underlying codes. Some points can be hidden off-screen or need scrolling or zooming. Values can be given in thousands. Check that you have **every** date code the chart shows and that each value is a whole-dollar integer, rounded only if the source is fractional.
4. Write the files in `repo/`:
   - `report.json`: exactly the object above.
   - `extract.txt`: the full extraction script, or exact reproducible agent instructions. Use placeholders such as `<CHART_URL>` in place of any signed URL, token or email.
   - `README.md`: a short description of what the repo is and how the values were extracted. No emails, tokens or sign-in links.
5. Run `python ga6.py publish` and then `python ga6.py submit <permalink>`.
6. If the score is below 1, the grader says how many values were exact. Re-check your extraction (units, rounding, missed dates, wrong ID), fix it, then publish and submit again. Repeat until you reach 1, or until about 30 seconds before the deadline.
7. Submit an early best-effort result as soon as you have a complete set of values, then improve it. A partial score beats nothing.

## Rules
- Never publish the student email, `quizSign`, any token or any signed chart URL. Don't modify `config.json`, `ga6.py` or `watcher.py`.
- Don't touch anything outside this folder.
- Finish with a one-paragraph summary: what the chart contained, how you extracted it, and the final grade.
