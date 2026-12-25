# BIDS validator

Checks a dataset against the BIDS specification. Runs on the whole dataset. Source:
`hive-worker/hive_worker/manifests/bids-validator.yaml`, image `bids-validator-worker/`.

- Starts automatically after a dataset is published (see [Upload and validate](../user/upload-validate.md)).
- Click **Validate** on the dataset to rerun it.
- Python: `h.validate(ds).wait().results()["valid"]`; `h.validate` takes no parameters.
- Command line: `girder-bids validate /collection/X/ds --wait`. Exit code 3 means the check did not pass.

A passing validation has no errors. Warnings do not fail it.

!!! warning "To verify"
    The validator was not run on a new dataset for this pass.
