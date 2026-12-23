"""recon-all su una sessione: python freesurfer_session.py /collection/X/ds001 01 01 ./out

Credenziali da GIRDER_API_URL e GIRDER_API_KEY. I parametri disponibili: h.freesurfer.usage().
"""
import sys

import girder_bids


def main(dataset, subject, session, dest):
    h = girder_bids.connect()
    ses = h.dataset(dataset).subject(subject).session(session)
    run = h.freesurfer.recon_all(ses, directive="-all", openmp=8)
    print("job", run.job_id, "->", run.command())  # il job continua anche se lo script si chiude
    run.wait()  # ore: in alternativa wait(timeout=...) e ricontrollare
    print(len(run.download(dest)), "files downloaded")  # dest/sub-<s>_ses-<s>/ come in una SUBJECTS_DIR


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    main(*sys.argv[1:])
