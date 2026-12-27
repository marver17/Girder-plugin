import gzip
import io
import json
import pytest

pytestmark = pytest.mark.plugin("nifti_viewer")
import numpy as np
import nibabel as nib

from girder.models.item import Item
from girder.models.upload import Upload
from pytest_girder.assertions import assertStatusOk


@pytest.fixture
def sample_nifti_file():
    """Create a sample NIfTI file for testing."""
    # Create a simple 3D array
    data = np.random.rand(64, 64, 32).astype(np.float32)
    
    # Create NIfTI image
    affine = np.eye(4)
    img = nib.Nifti1Image(data, affine)
    
    # Save to BytesIO
    # nib.save non accetta BytesIO: serializza e comprimi (i test usano .nii.gz)
    bio = io.BytesIO(gzip.compress(img.to_bytes()))
    
    return bio


@pytest.fixture
def sample_json_metadata():
    """Create sample JSON metadata."""
    metadata = {
        'EchoTime': 0.03,
        'RepetitionTime': 2.0,
        'FlipAngle': 90,
        'MagneticFieldStrength': 3.0,
        'Manufacturer': 'TestScanner',
        'ProtocolName': 'ProtocolloRossi',
        'SeriesDescription': 'SerieRossi',
        # identificativi: non devono finire nei metadati dell'item
        'InstitutionName': 'Ospedale Test',
        'DeviceSerialNumber': '12345',
        'StationName': 'MRC0001',
        'AcquisitionDateTime': '2026-01-01T10:00:00',
    }
    return json.dumps(metadata).encode('utf-8')


def test_nifti_plugin_load(server):
    """Test that the plugin loads correctly."""
    from girder.plugin import getPlugin
    
    plugin = getPlugin('nifti_viewer')
    assert plugin is not None
    assert plugin.DISPLAY_NAME == 'NIfTI Viewer'


def test_nifti_item_field_exposed(server, user):
    """Test that the 'nifti' field is exposed on items."""
    from girder.models.item import Item
    from girder.constants import AccessType
    
    # Check that 'nifti' is in exposed fields
    exposed_fields = Item()._filterKeys[AccessType.READ]
    assert 'nifti' in exposed_fields


def test_nifti_widgets_route_removed(server, admin, folder):
    """GET /item/:id/nifti_widgets non esiste più (meccanismo widget lato server rimosso)."""
    item = Item().createItem('x.nii.gz', admin, folder)
    for user in (admin, None):
        resp = server.request(path=f'/item/{item["_id"]}/nifti_widgets', method='GET', user=user)
        assert resp.status == '400 Bad Request'
        assert 'No matching route' in resp.json['message']


def test_widget_registration_event_not_handled(server):
    """Nessun handler legato a nifti_viewer.register_widgets, e i moduli widget sono spariti."""
    import importlib
    from girder import events

    assert 'nifti_viewer.register_widgets' not in events._mapping or \
        not events._mapping['nifti_viewer.register_widgets']
    for mod in ('widget_registry', 'widget_rest'):
        with pytest.raises(ImportError):
            importlib.import_module(f'girder_nifti_viewer.{mod}')


def test_parse_nifti_endpoint(server, user, admin, folder, sample_nifti_file):
    """Test the parseNifti API endpoint."""
    # Create an item
    item = Item().createItem('test_nifti', admin, folder)
    
    # Upload a NIfTI file
    Upload().uploadFromFile(
        sample_nifti_file,
        size=len(sample_nifti_file.getvalue()),
        name='test.nii.gz',
        parentType='item',
        parent=item,
        user=admin
    )
    
    # Call parseNifti endpoint
    resp = server.request(
        path=f'/item/{item["_id"]}/parseNifti',
        method='POST',
        user=admin
    )
    assertStatusOk(resp)
    
    # Verify that the item has nifti data
    item = Item().load(item['_id'], force=True)
    assert 'nifti' in item
    assert 'meta' in item['nifti']
    assert 'files' in item['nifti']
    
    # Check metadata fields
    meta = item['nifti']['meta']
    assert 'dims' in meta
    assert 'pixdim' in meta
    assert 'datatype' in meta
    assert 'orientation' in meta
    
    # Check dimensions match our test data
    assert meta['dims'] == [64, 64, 32]


def test_parse_nifti_with_json(server, user, admin, folder, sample_nifti_file, sample_json_metadata):
    """Test parsing NIfTI with JSON sidecar."""
    # Create an item
    item = Item().createItem('test_nifti_json', admin, folder)
    
    # Upload NIfTI file
    Upload().uploadFromFile(
        sample_nifti_file,
        size=len(sample_nifti_file.getvalue()),
        name='test.nii.gz',
        parentType='item',
        parent=item,
        user=admin
    )
    
    # Upload JSON file
    json_bio = io.BytesIO(sample_json_metadata)
    Upload().uploadFromFile(
        json_bio,
        size=len(sample_json_metadata),
        name='test.json',
        parentType='item',
        parent=item,
        user=admin
    )
    
    # Call parseNifti endpoint
    resp = server.request(
        path=f'/item/{item["_id"]}/parseNifti',
        method='POST',
        user=admin
    )
    assertStatusOk(resp)
    
    # Verify that the item has nifti data with JSON metadata
    item = Item().load(item['_id'], force=True)
    assert 'nifti' in item
    assert 'json_metadata' in item['nifti']['meta']
    
    # Check JSON metadata
    json_meta = item['nifti']['meta']['json_metadata']
    assert 'EchoTime' in json_meta
    assert json_meta['EchoTime'] == 0.03
    assert json_meta['Manufacturer'] == 'TestScanner'
    assert not {'InstitutionName', 'DeviceSerialNumber', 'StationName', 'AcquisitionDateTime'} & set(json_meta)
    
    # Check that both files are referenced (files è una lista di dict)
    files = item['nifti']['files']
    assert isinstance(files, list)
    names = {f['name'] for f in files}
    assert 'test.nii.gz' in names
    assert 'test.json' in names


def test_nifti_search_handler(server, admin, folder, sample_nifti_file, sample_json_metadata):
    """Test comprehensive metadata search handler."""
    from girder_nifti_viewer import niftiSubstringSearchHandler

    # Crea item NIfTI con metadati JSON
    item = Item().createItem('searchable_nifti', admin, folder)

    # Upload file NIfTI
    Upload().uploadFromFile(
        sample_nifti_file,
        size=len(sample_nifti_file.getvalue()),
        name='brain_t1_mprage.nii.gz',
        parentType='item',
        parent=item,
        user=admin
    )

    # Upload metadati JSON
    json_bio = io.BytesIO(sample_json_metadata)
    Upload().uploadFromFile(
        json_bio,
        size=len(sample_json_metadata),
        name='brain_t1_mprage.json',
        parentType='item',
        parent=item,
        user=admin
    )

    # Parse
    server.request(
        path=f'/item/{item["_id"]}/parseNifti',
        method='POST',
        user=admin
    )

    # Il search handler ritorna {"item": [ ...item dicts... ]}
    def _ids(query):
        results = niftiSubstringSearchHandler(
            query=query, types=['item'], user=admin, level=None
        )
        return {str(i['_id']) for i in results['item']}

    # Test 1: Ricerca per filename
    assert str(item['_id']) in _ids('brain')
    # Test 2: ProtocolName e SeriesDescription sono testo libero: non si cercano
    assert str(item['_id']) not in _ids('rossi')
    # Test 3: Ricerca per BIDS Manufacturer
    assert str(item['_id']) in _ids('TestScanner')
    # Test 4: Ricerca case-insensitive
    assert str(item['_id']) in _ids('testscanner')
    # Test 5: Ricerca valore numerico nelle dimensioni
    assert str(item['_id']) in _ids('64')


def test_search_conditions_escape_regex():
    """La query utente deve essere escapata prima di finire negli operatori
    MongoDB $regex: metacaratteri come '.*' o '[z-a]' non devono causare ReDoS,
    match arbitrari o regex non valide."""
    import re

    from girder_nifti_viewer import _buildSearchConditions

    for query in ['.*', 'a(b', 'a|b', '[z-a]', '^$']:
        conditions = _buildSearchConditions(query)
        regex_values = []
        for cond in conditions:
            value = next(iter(cond.values()))
            if isinstance(value, dict) and '$regex' in value:
                regex_values.append(value['$regex'])
        assert regex_values, f'attese condizioni $regex per query {query!r}'
        # Ogni $regex deve essere la versione escapata della query (letterale)
        for rv in regex_values:
            assert rv == re.escape(query)


def test_auto_parse_on_upload(server, admin, folder, sample_nifti_file):
    """Test automatic parsing on NIfTI file upload."""
    # Create an item
    item = Item().createItem('auto_parse_test', admin, folder)
    
    # Upload a NIfTI file (should trigger auto-parsing)
    Upload().uploadFromFile(
        sample_nifti_file,
        size=len(sample_nifti_file.getvalue()),
        name='auto.nii.gz',
        parentType='item',
        parent=item,
        user=admin
    )
    
    # Reload item and check if it has nifti data
    item = Item().load(item['_id'], force=True)
    
    # Note: Auto-parsing happens via event, might need a small delay in real scenarios
    # For this test, we verify the handler is registered
    from girder import events
    handlers = events._mapping.get('data.process', {})
    assert 'nifti_viewer' in handlers


# --- F0.c: privacy dei log e scritture non distruttive ---

def _upload(sample, item, user, name):
    return Upload().uploadFromFile(
        sample, size=len(sample.getvalue()), name=name,
        parentType='item', parent=item, user=user,
    )


@pytest.fixture
def plugin_log():
    """Raccoglie i record del logger del plugin (handler diretto: indipendente dalla propagazione)."""
    import logging

    records = []

    class _H(logging.Handler):
        def emit(self, record):
            records.append(record)

    logger = logging.getLogger('girder.plugins.nifti_viewer')
    handler, old_level = _H(level=logging.DEBUG), logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    yield records
    logger.removeHandler(handler)
    logger.setLevel(old_level)


def _log_text(records):
    # Messaggio formattato + traceback: entrambi finiscono nei log reali
    import logging

    fmt = logging.Formatter()
    return '\n'.join(fmt.format(r) for r in records)


def test_upload_parse_does_not_log_file_name(server, admin, folder, sample_nifti_file,
                                             plugin_log, ingest_queue):
    """Il parse in upload non scrive il nome del file nei log; l'ID Girder sì."""
    ingest_queue.inline = True
    item = Item().createItem('item_neutro', admin, folder)
    _upload(sample_nifti_file, item, admin, 'sub-SYNTHSOGGETTOA_T1w.nii.gz')

    assert 'nifti' in Item().load(item['_id'], force=True)  # il parse è davvero avvenuto
    text = _log_text(plugin_log)
    assert 'synthsoggettoa' not in text.lower()
    assert str(item['_id']) in text


def test_search_does_not_log_query(server, admin, folder, sample_nifti_file, plugin_log):
    """La ricerca non scrive la query dell'utente nei log (né nella query Mongo)."""
    from girder_nifti_viewer import niftiSubstringSearchHandler

    item = Item().createItem('item_neutro', admin, folder)
    _upload(sample_nifti_file, item, admin, 'a.nii.gz')
    server.request(path=f'/item/{item["_id"]}/parseNifti', method='POST', user=admin)
    plugin_log.clear()

    niftiSubstringSearchHandler(query='SYNTHQUERYB', types=['item'], user=admin, level=None)
    assert 'synthqueryb' not in _log_text(plugin_log).lower()


def test_search_does_not_log_item_names(server, admin, folder, sample_nifti_file, plugin_log):
    """I risultati di ricerca loggano l'ID dell'item, non il suo nome."""
    from girder_nifti_viewer import niftiSubstringSearchHandler

    item = Item().createItem('SYNTH_ITEM_C', admin, folder)
    _upload(sample_nifti_file, item, admin, 'a.nii.gz')
    server.request(path=f'/item/{item["_id"]}/parseNifti', method='POST', user=admin)
    plugin_log.clear()

    res = niftiSubstringSearchHandler(query='nii', types=['item'], user=admin, level=None)
    assert any(i['_id'] == item['_id'] for i in res['item'])
    assert 'synth_item_c' not in _log_text(plugin_log).lower()


def test_async_parse_preserves_concurrent_diadema_field(server, admin, folder,
                                                        sample_nifti_file, monkeypatch):
    """Un campo `diadema` scritto mentre l'ingest lavora sopravvive alla sua scrittura."""
    import girder_nifti_viewer as nv

    item = Item().createItem('race', admin, folder)
    f = _upload(sample_nifti_file, item, admin, 'r.nii.gz')

    real_parse = nv._parseNiftiFile

    def parse_then_concurrent_write(file):
        meta = real_parse(file)
        Item().collection.update_one({'_id': item['_id']}, {'$set': {'diadema': {'mriqc': {'status': 'running'}}}})
        return meta

    monkeypatch.setattr(nv, '_parseNiftiFile', parse_then_concurrent_write)
    nv._ingestNiftiFile(dict(f))

    after = Item().load(item['_id'], force=True)
    assert 'nifti' in after
    assert after.get('diadema') == {'mriqc': {'status': 'running'}}


def test_upload_queues_ingest_on_local_queue(server, admin, folder, sample_nifti_file, ingest_queue):
    """F1.e: l'upload accoda solo l'ID del file; il parse non avviene nel processo di Girder."""
    from girder_nifti_viewer.tasks import nifti_ingest

    item = Item().createItem('queued', admin, folder)
    f = _upload(sample_nifti_file, item, admin, 'q.nii.gz')
    Upload().uploadFromFile(io.BytesIO(b'{}'), size=2, name='q.json', parentType='item', parent=item, user=admin)

    assert ingest_queue == [str(f['_id'])]  # il .json non accoda nulla
    assert 'nifti' not in Item().load(item['_id'], force=True)
    assert nifti_ingest.queue == 'local'


def test_upload_survives_unreachable_broker(server, admin, folder, sample_nifti_file, monkeypatch, plugin_log):
    from girder_nifti_viewer import tasks

    def down(*a, **k):
        raise ConnectionError('broker down')

    monkeypatch.setattr(tasks.nifti_ingest, 'apply_async', down)
    item = Item().createItem('nobroker', admin, folder)
    f = _upload(sample_nifti_file, item, admin, 'sub-SYNTHX_T1w.nii.gz')
    assert f['_id']
    text = _log_text(plugin_log)
    assert 'ConnectionError' in text and 'synthx' not in text.lower()


def test_ingest_is_atomic_and_idempotent_on_files(server, admin, folder, sample_nifti_file):
    """Due ingest dello stesso item non si perdono voci di `files`; ripetere un ingest non duplica."""
    from girder_nifti_viewer import _ingestNiftiFile

    item = Item().createItem('two', admin, folder)
    a = _upload(sample_nifti_file, item, admin, 'a.nii.gz')
    sample_nifti_file.seek(0)
    b = _upload(sample_nifti_file, item, admin, 'b.nii.gz')
    for f in (a, b, a):
        _ingestNiftiFile(dict(f))
    names = [x['name'] for x in Item().load(item['_id'], force=True)['nifti']['files']]
    assert sorted(names) == ['a.nii.gz', 'b.nii.gz']


def test_ingest_tolerates_unreadable_sidecar(server, admin, folder, sample_nifti_file):
    from girder_nifti_viewer import _ingestNiftiFile

    item = Item().createItem('badjson', admin, folder)
    Upload().uploadFromFile(io.BytesIO(b'{not json'), size=9, name='x.JSON', parentType='item',
                            parent=item, user=admin)
    f = _upload(sample_nifti_file, item, admin, 'x.nii.gz')
    _ingestNiftiFile(dict(f))
    meta = Item().load(item['_id'], force=True)['nifti']['meta']
    assert 'dims' in meta and 'json_metadata' not in meta


def test_parse_item_preserves_concurrent_diadema_field(server, admin, folder,
                                                       sample_nifti_file, monkeypatch):
    """Stessa garanzia per il parse sincrono (parseNifti): `diadema` non viene cancellato."""

    item = Item().createItem('race2', admin, folder)
    _upload(sample_nifti_file, item, admin, 'r.nii.gz')

    real_load = Item.load

    def load_then_write_diadema(self, id, *a, **kw):
        # Scrittore concorrente subito dopo che la route ha caricato l'item: il documento
        # in mano al parser è ormai stantio.
        doc = real_load(self, id, *a, **kw)
        if doc is not None and str(doc['_id']) == str(item['_id']):
            self.collection.update_one({'_id': doc['_id']}, {'$set': {'diadema': {'mriqc': {'status': 'running'}}}})
        return doc

    monkeypatch.setattr(Item, 'load', load_then_write_diadema)
    resp = server.request(path=f'/item/{item["_id"]}/parseNifti', method='POST', user=admin)
    monkeypatch.undo()
    assertStatusOk(resp)

    after = Item().load(item['_id'], force=True)
    assert 'nifti' in after
    assert after.get('diadema') == {'mriqc': {'status': 'running'}}


def test_parse_nifti_requires_data_write_scope(server, admin, folder, sample_nifti_file, monkeypatch):
    """Un token con solo DATA_READ non può invocare parseNifti (scrive sull'item)."""
    from girder.constants import TokenScope
    from girder.models.token import Token

    item = Item().createItem('scope', admin, folder)
    _upload(sample_nifti_file, item, admin, 's.nii.gz')

    token = Token().createToken(admin, scope=[TokenScope.DATA_READ])
    resp = server.request(path=f'/item/{item["_id"]}/parseNifti', method='POST', token=token)
    assert resp.status.split()[0] in ("401", "403")


def test_upload_stores_only_whitelisted_sidecar_fields(server, admin, folder, sample_nifti_file,
                                                       sample_json_metadata, monkeypatch):
    """I0: anche l'ingest all'upload filtra il sidecar e lo mette sotto json_metadata."""

    from girder_nifti_viewer import _ingestNiftiFile

    item = Item().createItem('upload_sidecar', admin, folder)
    Upload().uploadFromFile(io.BytesIO(sample_json_metadata), size=len(sample_json_metadata),
                            name='s.json', parentType='item', parent=item, user=admin)
    nii = Upload().uploadFromFile(sample_nifti_file, size=len(sample_nifti_file.getvalue()),
                                  name='s.nii.gz', parentType='item', parent=item, user=admin)
    _ingestNiftiFile(nii)  # il corpo del task, eseguito in linea

    meta = Item().load(item['_id'], force=True)['nifti']['meta']
    assert meta['json_metadata']['EchoTime'] == 0.03
    for key in ('InstitutionName', 'DeviceSerialNumber', 'StationName', 'AcquisitionDateTime'):
        assert key not in meta and key not in meta['json_metadata']


def test_search_ignores_identifying_sidecar_fields():
    from girder_nifti_viewer import _buildSearchConditions

    fields = {k for c in _buildSearchConditions('x') for k in c}
    assert not any(f.split('.')[-1].startswith(('Institution', 'DeviceSerial', 'Station')) for f in fields)


def test_scrub_stored_sidecars_cleans_old_items(admin, folder):
    """Migrazione: item ingeriti prima di I0, con sidecar intero in json_metadata o fuso in meta."""
    from girder_nifti_viewer import scrubStoredSidecars

    old_parse = Item().createItem('old_parse', admin, folder)
    old_upload = Item().createItem('old_upload', admin, folder)
    header = {'dims': [2, 2, 2], 'orientation': 'RAS'}
    Item().update({'_id': old_parse['_id']}, {'$set': {'nifti': {'files': [{'name': 'a'}], 'meta': {
        **header, 'json_metadata': {'EchoTime': 0.03, 'InstitutionName': 'H', 'StationName': 'S'}}}}})
    Item().update({'_id': old_upload['_id']}, {'$set': {'diadema': {'mriqc': {'status': 'success'}},
                                                     'nifti': {'files': [], 'meta': {
        **header, 'RepetitionTime': 2.0, 'DeviceSerialNumber': '1', 'PatientName': 'X'}}}})

    assert scrubStoredSidecars() == 2
    a = Item().load(old_parse['_id'], force=True)
    b = Item().load(old_upload['_id'], force=True)
    assert a['nifti'] == {'files': [{'name': 'a'}], 'meta': {**header, 'json_metadata': {'EchoTime': 0.03}}}
    assert b['nifti']['meta'] == {**header, 'json_metadata': {'RepetitionTime': 2.0}}
    assert b['diadema'] == {'mriqc': {'status': 'success'}}
    assert scrubStoredSidecars() == 0  # idempotente


def test_scrub_skips_item_rewritten_meanwhile(admin, folder, monkeypatch):
    """Un parse concorrente fra la lettura e la scrittura vince: la migrazione non lo sovrascrive."""
    import girder_nifti_viewer as nv

    item = Item().createItem('raced', admin, folder)
    Item().update({'_id': item['_id']}, {'$set': {'nifti': {'files': [], 'meta': {'dims': [1], 'StationName': 'S'}}}})
    fresh = {'dims': [2], 'json_metadata': {'EchoTime': 0.01}}
    real_find = Item().find

    def find_then_race(*a, **k):
        docs = list(real_find(*a, **k))
        Item().update({'_id': item['_id']}, {'$set': {'nifti.meta': fresh}})
        return docs

    monkeypatch.setattr(Item, 'find', lambda self, *a, **k: find_then_race(*a, **k))
    assert nv.scrubStoredSidecars() == 0
    assert Item().load(item['_id'], force=True)['nifti']['meta'] == fresh


def test_ingest_task_body_and_worker_registration(server, admin, folder, sample_nifti_file):
    """Il task tollera un file cancellato prima di partire; il plugin worker espone il modulo dei task."""
    from bson import ObjectId

    from girder_nifti_viewer.tasks import nifti_ingest
    from girder_nifti_viewer.worker_plugin import NiftiWorkerPlugin

    nifti_ingest.run(str(ObjectId()))  # file inesistente: nessuna eccezione
    item = Item().createItem('run', admin, folder)
    f = _upload(sample_nifti_file, item, admin, 'r.nii.gz')
    nifti_ingest.run(str(f['_id']))
    assert Item().load(item['_id'], force=True)['nifti']['meta']['dims']

    import importlib
    for mod in NiftiWorkerPlugin(None).task_imports():
        importlib.import_module(mod)


def test_ingest_does_not_duplicate_legacy_file_entry(server, admin, folder, sample_nifti_file):
    """Voce scritta dal vecchio thread con un `created` diverso: stesso id, nessun doppione."""
    from girder_nifti_viewer import _ingestNiftiFile

    item = Item().createItem('legacy', admin, folder)
    f = _upload(sample_nifti_file, item, admin, 'l.nii.gz')
    Item().update({'_id': item['_id']}, {'$set': {'nifti': {'meta': {}, 'files': [
        {'id': str(f['_id']), 'name': 'l.nii.gz', 'size': 1, 'created': '2020-01-01T00:00:00.123456'}]}}})
    _ingestNiftiFile(dict(f))
    assert len(Item().load(item['_id'], force=True)['nifti']['files']) == 1


# --- revisione di sicurezza: valori non finiti, limiti di lettura, risposte filtrate ---

def _nii(affine=None, klass=nib.Nifti1Image):
    img = klass(np.zeros((4, 4, 4), np.float32), np.eye(4) if affine is None else affine)
    return io.BytesIO(gzip.compress(img.to_bytes()))


def _parse(server, item, user):
    return server.request(path=f'/item/{item["_id"]}/parseNifti', method='POST', user=user)


def test_non_finite_values_do_not_break_item_listing(server, admin, folder):
    item = Item().createItem('huge', admin, folder)
    _upload(_nii(np.diag([1e30, 1e30, 1e30, 1])), item, admin, 'h.nii.gz')
    _upload(io.BytesIO(b'{"EchoTime": NaN, "SliceTiming": [0, 1e999]}'), item, admin, 'h.json')
    assertStatusOk(_parse(server, item, admin))

    resp = server.request(path='/item', params={'folderId': str(folder['_id'])}, user=admin)
    assertStatusOk(resp)
    meta = resp.json[0]['nifti']['meta']
    assert meta['voxelSize'] is None and meta['voxel_volume'] is None
    assert meta['json_metadata'] == {'EchoTime': None, 'SliceTiming': [0, None]}


@pytest.mark.parametrize('bad', [np.nan, np.inf])
def test_non_finite_header_does_not_break_the_folder(server, admin, folder, bad):
    """#52 M1: pixdim e affine non finiti nell'header."""
    img = nib.Nifti1Image(np.zeros((4, 4, 4), np.float32), None)
    img.header['pixdim'][1] = bad
    img.header['srow_x'] = [bad, 0, 0, 0]
    img.header['sform_code'] = 1
    item = Item().createItem('nan', admin, folder)
    _upload(io.BytesIO(gzip.compress(img.to_bytes())), item, admin, 'n.nii.gz')
    _parse(server, item, admin)

    resp = server.request(path='/item', params={'folderId': str(folder['_id'])}, user=admin)
    assertStatusOk(resp)
    assert [i['name'] for i in resp.json] == ['nan']


def test_oversized_sidecar_is_ignored(server, admin, folder, plugin_log):
    item = Item().createItem('bigjson', admin, folder)
    _upload(_nii(), item, admin, 'b.nii.gz')
    _upload(io.BytesIO(b'{"EchoTime": 1}' + b' ' * (1024 * 1024)), item, admin, 'b.json')
    assertStatusOk(_parse(server, item, admin))

    assert 'json_metadata' not in Item().load(item['_id'], force=True)['nifti']['meta']
    assert 'SidecarTooLarge' in _log_text(plugin_log)


def test_parse_reads_only_the_header(server, admin, folder, monkeypatch):
    """Niente copia su disco: dal file si legge solo quanto serve all'header (NIfTI-2 compreso)."""
    import shutil

    item = Item().createItem('n2', admin, folder)
    _upload(_nii(np.diag([2, 3, 4, 1]), nib.Nifti2Image), item, admin, 'n.nii.gz')

    def no_copy(*a, **k):
        raise AssertionError('il file non va copiato per intero')

    monkeypatch.setattr(shutil, 'copyfileobj', no_copy)
    resp = _parse(server, item, admin)
    monkeypatch.undo()
    assertStatusOk(resp)
    meta = resp.json['nifti']['meta']
    assert meta['file_type'] == 'NIfTI-2' and meta['pixdim'] == [2.0, 3.0, 4.0] and meta['dims'] == [4, 4, 4]


def test_parse_error_does_not_leak_temporary_path(server, admin, folder):
    item = Item().createItem('broken', admin, folder)
    _upload(io.BytesIO(b'not a nifti'), item, admin, 'x.nii')
    resp = _parse(server, item, admin)
    assert resp.status == '400 Bad Request'
    assert '/' not in resp.json['message']


def test_parse_response_is_filtered(server, admin, folder):
    item = Item().createItem('filtered', admin, folder)
    Item().update({'_id': item['_id']}, {'$set': {'internalOnly': 'x'}})
    _upload(_nii(), item, admin, 'f.nii.gz')
    resp = _parse(server, item, admin)
    assertStatusOk(resp)
    assert 'nifti' in resp.json and 'internalOnly' not in resp.json


@pytest.mark.parametrize("sidecar", [
    {"ImageType": json.loads("[" * 700 + "]" * 700)},
    {"EchoTime": 10 ** 30},
    {"ProtocolName": "\ud800"},
    {"ImageType": {"a\u0000": 1}},
])
def test_hostile_sidecar_is_dropped_not_500(server, sidecar):
    from girder_nifti_viewer import _filterSidecar

    assert _filterSidecar(sidecar) == {}
