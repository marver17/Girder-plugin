"""Punto di ingresso: python -m diadema_trame.main --data-dir /data --lut /data/FreeSurferColorLUT.txt"""
from trame.app import get_server

from .core import DerivativesApp


def main():
    server = get_server()
    server.cli.add_argument("--data-dir", help="cartella con T1w/aseg/lesions .nii.gz")
    server.cli.add_argument("--lut", help="FreeSurferColorLUT.txt")
    args, _ = server.cli.parse_known_args()
    DerivativesApp(server, data_dir=args.data_dir, lut_path=args.lut)
    server.start()


if __name__ == "__main__":
    main()
