# Requirements

**You need:** a Linux or macOS host with Docker, a shell, and enough free disk for the images and the data. The
FreeSurfer image is tens of GB and the LST-AI image is about 19 GB. The assetstore grows with every upload and result.
Girder refuses uploads when the assetstore disk is nearly full ([Testing and full deployments](deployments.md)).

## Software

| Item | Version | Used for |
|---|---|---|
| Docker Engine and Compose plugin | recent (`docker compose version` works) | All stacks |
| Git | any | Getting the repository |
| Node.js and npm | 22 recommended (the image uses 22) | `bash build-frontend.sh` on the host |
| Browser | recent Chrome, Firefox or Edge | Web interface |
| Python | 3.10 or later for the client | Python client, on your own PC only |

## Accounts and files

- An **admin** account in Girder. How it is created depends on the stack:
    - development stack: the first account registered on an empty database becomes admin;
    - testing and full stacks: the bootstrap creates it from `GIRDER_ADMIN_LOGIN` and `GIRDER_ADMIN_PASSWORD`. The
      password is required at the first start: an empty value or `changeme_admin` stops Girder.
- For FreeSurfer: a valid `freesurfer_license.txt`. It is git-ignored and must be provided on each host.
- For TLS (full stack): a DNS name or the IP that users type. The stack creates the internal CA.

!!! warning "Never commit secrets"
    `.env`, `freesurfer_license.txt`, the internal CA files and `deploy/remote-worker/k8s/secret.yaml` are git-ignored.
    Keep them per environment. Do not copy a value from one environment into another as a default.

## Check before you start

1. Run `docker version` and `docker compose version`.
2. You should see a server version and a Compose version, with no error.
3. Check the free disk space where Docker stores its images: `df -h /var/lib/docker`.

## Next

- Development stack: [Development stack](dev-stack.md)
- Production-like stacks: [Testing and full deployments](deployments.md)
- Kubernetes, including RKE2: [Kubernetes](kubernetes.md) (it has its own cluster requirements)
