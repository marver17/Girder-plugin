"""
Migrazione I0, una volta per ambiente: applica la whitelist del sidecar agli item gia' ingeriti.
    docker compose exec girder girder shell /workspace/nifti_viewer/scripts/scrub_sidecars.py
"""
from girder_nifti_viewer import scrubStoredSidecars

print(f"items cleaned: {scrubStoredSidecars()}")
