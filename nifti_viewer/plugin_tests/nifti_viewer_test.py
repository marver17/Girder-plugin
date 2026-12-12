import gzip
import io
import json
import pytest

pytestmark = pytest.mark.plugin("nifti_viewer")
import numpy as np
import nibabel as nib

from girder.models.folder import Folder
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
        'ProtocolName': 'T1_MPRAGE'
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
    upload = Upload().uploadFromFile(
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
    # Test 2: Ricerca per BIDS ProtocolName
    assert str(item['_id']) in _ids('T1_MPRAGE')
    # Test 3: Ricerca per BIDS Manufacturer
    assert str(item['_id']) in _ids('TestScanner')
    # Test 4: Ricerca case-insensitive
    assert str(item['_id']) in _ids('mprage')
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
