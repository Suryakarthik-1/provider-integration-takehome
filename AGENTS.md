# Provider integration take-home

- Work from this directory. The provider is `provider/mock_provider.py`, the legacy API is `service/app.py`, and the new API is `wrapper/app.py`. Shared response codes live in `common/envelope.py`. Read `provider/PROVIDER_DOCS.md` before changing provider calls.
- Use Python 3.11+ and install `requirements.txt` in a virtual environment. Run `python -m pytest -q` here. Tests use the in-process synthetic provider without network access.
- For local manual checks, run `uvicorn provider.mock_provider:app --port 9000`, `PROVIDER_URL=http://127.0.0.1:9000 uvicorn service.app:app --port 8000`, and `PROVIDER_URL=http://127.0.0.1:9000 uvicorn wrapper.app:app --port 8001` in separate terminals. Use one worker. If a port is occupied, choose a free one and keep `PROVIDER_URL` aligned with the mock port.
- Use synthetic data and the local mock only. Keep registration numbers, director names and raw provider bodies out of runtime logs. Keep the brief, archive, credentials and personal files outside Git.
- Show a behavior-level failure against the baseline before fixing a legacy defect. Run the same check after the fix and the full suite before committing. Keep genuine milestone commits and inspect their contents and push destination before pushing. Record actual results and preserve push history.
- Keep the wrapper's outage circuit breaker separate from billing and replay state. Use the injectable clock in `wrapper/breaker.py` to test cooldowns without sleeps.
