"""MRIQC su una sessione: python mriqc_session.py /collection/X/ds001 01 01 ./out

Credenziali da GIRDER_API_URL e GIRDER_API_KEY.
"""
import sys

import girder_bids


def main(dataset, subject, session, dest):
    h = girder_bids.connect()
    ses = h.dataset(dataset).subject(subject).session(session)
    run = h.mriqc.run(ses)
    print("job", run.job_id)  # da conservare: il job continua anche se lo script si chiude
    run.wait()
    for modality, metrics in run.results().get("modalities", {}).items():
        print(modality, {k: metrics[k] for k in ("snr_total", "cnr", "cjv", "efc") if k in metrics})
    print(len(run.download(dest)), "files downloaded")


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    main(*sys.argv[1:])
