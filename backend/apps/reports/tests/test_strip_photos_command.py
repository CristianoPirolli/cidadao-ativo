"""Limpeza dos metadados (localização, aparelho) das fotos enviadas antes da correção."""
import io
import os
import stat

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management import call_command
from PIL import Image

from apps.reports.models import Report

COMMAND = 'strip_photo_metadata'


def photo(name, *, with_metadata=True):
    """Salva uma foto como as antigas eram guardadas: o arquivo original, sem limpeza."""
    buffer = io.BytesIO()
    options = {}
    if with_metadata:
        exif = Image.Exif()
        exif[0x010F] = 'Fabricante do celular'
        exif.get_ifd(0x8825)[1] = 'S'  # bloco de GPS
        options['exif'] = exif
    Image.new('RGB', (40, 20), 'red').save(buffer, format='JPEG', **options)
    return default_storage.save(name, ContentFile(buffer.getvalue()))


def report_with(citizen, image_path):
    return Report.objects.create(
        user=citizen, title='Buraco', category='via_publica', description='Buraco na rua',
        lat=-27.17, lng=-51.50, image_path=image_path,
    )


def read(name):
    with default_storage.open(name) as handle:
        return handle.read()


def run(*args):
    out = io.StringIO()
    call_command(COMMAND, *args, stdout=out, stderr=out)
    return out.getvalue()


@pytest.mark.django_db
class TestStripPhotoMetadata:
    def test_removes_location_and_device_data(self, citizen):
        name = photo('antiga.jpg')
        report_with(citizen, name)

        output = run()

        with Image.open(default_storage.path(name)) as image:
            assert not image.getexif()
        assert '1 foto(s) limpa(s)' in output

    def test_keeps_file_readable_by_the_web_server(self, citizen):
        name = photo('permissao.jpg')
        os.chmod(default_storage.path(name), 0o644)
        report_with(citizen, name)

        run()

        assert stat.S_IMODE(os.stat(default_storage.path(name)).st_mode) == 0o644

    def test_clean_photo_is_not_recompressed(self, citizen):
        name = photo('limpa.jpg', with_metadata=False)
        report_with(citizen, name)
        before = read(name)

        output = run()

        assert read(name) == before
        assert '0 foto(s) limpa(s)' in output

    def test_dry_run_changes_nothing(self, citizen):
        name = photo('simulada.jpg')
        report_with(citizen, name)
        before = read(name)

        output = run('--dry-run')

        assert read(name) == before
        assert '1 foto(s) seriam limpa(s)' in output

    def test_bad_files_are_reported_and_do_not_stop_the_others(self, citizen):
        report_with(citizen, 'sumiu.jpg')
        report_with(citizen, default_storage.save('quebrada.jpg', ContentFile(b'nao e uma imagem')))
        name = photo('boa.jpg')
        report_with(citizen, name)

        output = run()

        with Image.open(default_storage.path(name)) as image:
            assert not image.getexif()
        assert 'sumiu.jpg' in output
        assert 'quebrada.jpg' in output
        assert '1 foto(s) limpa(s)' in output
