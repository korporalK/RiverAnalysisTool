## Summary

<!-- Briefly describe what this Pull Request changes and why. -->

## Linked Issue(s)

<!-- e.g., Closes #123 -->

## Type of Change

- [ ] Bug fix (non-breaking change fixing an issue)
- [ ] New feature / scientific improvement (maintains `.pyt` ↔ `river_analysis` parity)
- [ ] Documentation / examples / river configuration update
- [ ] Downstream modification / fix shared upstream under AGPL-3.0 / CC BY-SA 4.0

## Verification Checklist

- [ ] Ran `river-analysis doctor` and relevant `pytest` suites locally
- [ ] If `toolbox/RiverAnalysisTools.pyt` parameters/help changed, ran `python scripts/dev/update_toolbox_metadata.py`
- [ ] Ran `python scripts/dev/build_docs_site.py --out _site` and `pytest tests/test_docs_site_build.py` with zero broken links
- [ ] Confirmed no API secrets, credentials, or untracked `.gdb`/`.aprx`/raster artifacts are staged
- [ ] Reviewed [`LICENSE`](LICENSE) (AGPL-3.0), [`LICENSE-DATA`](LICENSE-DATA) (CC BY-SA 4.0), and [`CONTRIBUTING.md`](CONTRIBUTING.md)
