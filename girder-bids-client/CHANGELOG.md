# Changelog

## 1.0.0b1

### Added

- Datasets without sessions: `Subject.units()` and `Dataset.units()` return the sessions, or the subject itself when
  it has data folders and no `ses-*` folder. Such a unit can be launched, waited for and downloaded like a session;
  its `label` is `None`.

### Changed

- Only `sub-<label>` and `ses-<label>` folders (with a hyphen) are recognised, as on the server: `sub_01` and
  `ses_01` are no longer listed.
- `connect(api_key=...)` sends the key in the request body instead of the query string, so it no longer appears
  in HTTP access logs.
