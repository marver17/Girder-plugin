"""GirderClient finto con risposte scritte a mano: nessuna rete."""
import contextlib
import json
from pathlib import Path

from girder_client import HttpError

MANIFESTS = {
    "mriqc": {"description": "MRIQC", "inputs": {"mode": "all_matching"}, "params": {
        "modality": {"type": "enum", "values": ["T1w", "T2w"], "optional": True},
        "timeout": {"type": "integer", "default": 1800, "min": 300, "max": 82800}}},
    "bids-validator": {"level": "dataset", "inputs": {"mode": "dataset"}, "params": {}},
}


def http_error(status, message, extra=None):
    return HttpError(status, json.dumps({"message": message, "extra": extra}), "http://x/y?path=sub-01", "GET")


class FakeGC:
    def __init__(self):
        self.folders, self.items, self.files = {}, {}, {}
        self.routes = {("GET", "bids_hive/tools"): MANIFESTS}
        self.calls = []

    # albero
    def folder(self, fid, name, parent, parent_type="folder"):
        self.folders[fid] = {"_id": fid, "name": name, "parentId": parent, "parentCollection": parent_type,
                             "_modelType": "folder"}
        return self.folders[fid]

    def item(self, folder_id, *names):
        iid = f"i{len(self.items)}"
        self.items[iid] = {"_id": iid, "name": names[0], "folderId": folder_id}
        for n in names:
            fid = f"f{len(self.files)}"
            self.files[fid] = {"_id": fid, "name": n, "itemId": iid}

    # API usata dal client
    def _route(self, method, path, params):
        self.calls.append((method, path, params))
        if method == "GET" and (method, path) not in self.routes:
            if path.startswith("job/"):
                return {"log": []}
            if path.endswith("/results"):
                return {"diadema": {}}
        out = self.routes[(method, path)]
        if isinstance(out, list) and out and out[0] == "seq":  # risposte in sequenza, l'ultima si ripete
            out = out.pop(1) if len(out) > 2 else out[1]
        if isinstance(out, Exception):
            raise out
        return out

    def get(self, path, parameters=None):
        return self._route("GET", path, parameters)

    def post(self, path, parameters=None, json=None):
        return self._route("POST", path, json if json is not None else parameters)

    def getItem(self, iid):
        if iid not in self.items:
            raise http_error(400, f"Invalid item id ({iid}).")
        return self.items[iid]

    def getFolder(self, fid):
        return self.folders[fid]

    def listFolder(self, parent, parentFolderType="folder", name=None):
        return [f for f in self.folders.values() if f["parentId"] == parent
                and f["parentCollection"] == parentFolderType and name in (None, f["name"])]

    def listItem(self, folder_id, name=None):
        return [i for i in self.items.values() if i["folderId"] == folder_id and name in (None, i["name"])]

    def listFile(self, item_id):
        return [f for f in self.files.values() if f["itemId"] == item_id]

    def downloadFile(self, fid, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(fid)

    def session(self):
        return contextlib.nullcontext()

    def resourceLookup(self, path):
        raise http_error(400, f"Path not found: {path}")


class UploadFakeGC(FakeGC):
    """Scritture usate dall'upload: cartelle, file, cancellazioni."""

    def __init__(self):
        super().__init__()
        self.uploaded, self.deleted, self.replaced = [], [], []

    def listFolder(self, parent, parentFolderType="folder", name=None):
        return super().listFolder(parent, parentFolderType, name)

    def loadOrCreateFolder(self, name, parent, parent_type):
        found = self.listFolder(parent, parent_type, name=name)
        return found[0] if found else self.folder(f"{parent}/{name}", name, parent, parent_type)

    def uploadFileToFolder(self, folder_id, path, filename=None):
        self.uploaded.append((folder_id, filename))

    def uploadFileContents(self, file_id, stream, size):
        assert len(stream.read()) == size
        self.replaced.append(file_id)

    def delete(self, path):
        self.deleted.append(path)
