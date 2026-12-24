"""
Remove localização, aparelho e data das fotos de chamados enviadas antes de a
limpeza automática existir.

Só regrava as fotos que têm metadados, para não recomprimir as demais. Pode ser
executado mais de uma vez. Faça uma cópia das fotos antes, porque os arquivos
são substituídos: ``docker compose exec backend python manage.py strip_photo_metadata --dry-run``.
"""
import os
import shutil
import tempfile

from django.conf import settings
from django.core.management.base import BaseCommand
from PIL import Image

from apps.core.services.files import strip_image_metadata
from apps.reports.models import Report

# Chaves que o Pillow expõe quando a imagem carrega dados sobre quem a fez
METADATA_KEYS = {'exif', 'xmp', 'XML:com.adobe.xmp', 'comment', 'photoshop'}


def has_metadata(path: str) -> bool:
    with Image.open(path) as image:
        image.load()
        return bool(image.getexif() or METADATA_KEYS & image.info.keys() or getattr(image, 'text', None))


def rewrite_without_metadata(path: str) -> None:
    """Troca o arquivo de uma vez, mantendo as permissões (o Nginx precisa lê-lo)."""
    with open(path, 'rb') as original:
        clean = strip_image_metadata(original).read()
    handle, temporary = tempfile.mkstemp(dir=os.path.dirname(path))
    try:
        with os.fdopen(handle, 'wb') as output:
            output.write(clean)
        shutil.copymode(path, temporary)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


class Command(BaseCommand):
    help = 'Remove os metadados (GPS, aparelho, data) das fotos de chamados já enviadas.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Só lista o que seria limpo.')

    def handle(self, *args, dry_run=False, **options):
        names = (
            Report.objects.exclude(image_path__isnull=True).exclude(image_path='')
            .values_list('image_path', flat=True)
        )
        cleaned = failed = 0
        # A foto é servida pelo nome do arquivo, na raiz da pasta de mídia
        for name in sorted({os.path.basename(path) for path in names}):
            path = os.path.join(settings.MEDIA_ROOT, name)
            try:
                if not has_metadata(path):
                    continue
                if dry_run:
                    self.stdout.write(f'[simulação] {name}')
                else:
                    rewrite_without_metadata(path)
                cleaned += 1
            except (OSError, ValueError, SyntaxError) as error:
                failed += 1
                self.stderr.write(f'Não foi possível tratar {name}: {error}')

        action = 'seriam limpa(s)' if dry_run else 'limpa(s)'
        self.stdout.write(self.style.SUCCESS(f'{cleaned} foto(s) {action}, {failed} com erro.'))
