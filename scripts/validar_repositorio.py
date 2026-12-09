#!/usr/bin/env python3
"""Validación offline; no comprueba reproducción ni descarga video."""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from catalogos_clasica import cargar_canales, leer, url_hls_valida
from generar_lista import CATEGORIES, build

ROOT = Path(__file__).resolve().parents[1]


def main():
    all_hls = cargar_canales()
    manual = leer('fuentes_usuario_argentina_20261123.json')['canales']
    youtube = leer('youtube_en_vivo.json')['canales']
    assert all_hls and youtube, 'Catálogos vacíos'
    assert len({c['tvg_id'] for c in all_hls}) == len(all_hls), 'IDs HLS duplicados'
    assert len({c['tvg_id'] for c in youtube}) == len(youtube), 'Canales YouTube duplicados'

    for channel in all_hls:
        assert channel.get('pais') and channel.get('categoria') == channel['pais'] + ' TV', 'País/categoría inválido: ' + channel['nombre']
        url = channel['url'].strip()
        assert url_hls_valida(url, channel), 'Señal HLS no válida: ' + channel['nombre']
        for field in ('user_agent', 'referrer'):
            val = channel.get(field, '')
            assert isinstance(val, str) and len(val) <= 240 and not re.search(r'[\r\n]', val), 'Encabezado inválido'
        backups = channel.get('backups', [])
        max_backups = 64 if (channel.get('origen') == 'catalogo_usuario_20261123' or channel.get('_ediciones_publicadas') or channel.get('_flow')) else 2
        assert isinstance(backups, list) and len(backups) <= max_backups, 'Demasiados respaldos'
        for backup in backups:
            assert isinstance(backup, dict), 'Respaldo no válido'
            backup_url = backup.get('url', '')
            assert url_hls_valida(backup_url, channel, respaldo=True), 'Respaldo no válido: ' + channel['nombre']
            headers = backup.get('headers', {})
            assert isinstance(headers, dict), 'Encabezados de respaldo inválidos'
            assert all(isinstance(k, str) and isinstance(v, str)
                       and not re.search(r'[\r\n]', k + v)
                       and k.lower() not in ('cookie', 'authorization')
                       for k, v in headers.items()), 'Credencial o encabezado inválido'

    if manual:
        assert len({c['nombre'].casefold() for c in manual}) == len(manual), 'Canales usuario repetidos'
        assert all(c.get('logo', '').startswith('https://') for c in manual), 'Canal usuario sin logo'
        assert all(c.get('backups') is not None for c in manual), 'Falta inventario de respaldos usuario'
        assert all(c.get('categoria') == 'Argentina TV' for c in manual), 'Categoría usuario fuera de Argentina TV'
        assert len({x for c in manual for x in [c['url'], *(b['url'] for b in c['backups'])]}) == sum(1 + len(c['backups']) for c in manual), 'Fuentes de usuario repetidas'

    for channel in youtube:
        url = channel['url_permanente'].strip()
        parts = urlsplit(url)
        assert parts.scheme == 'https' and parts.hostname in {'youtube.com', 'www.youtube.com'}
        es_video = channel.get('tipo') == 'youtube_video'
        if es_video:
            vid = channel.get('video_id') or channel.get('video_id_pendiente', '')
            assert re.fullmatch(r'[A-Za-z0-9_-]{11}', vid), 'video_id inválido: ' + channel['nombre']
            assert url == f'https://www.youtube.com/watch?v={vid}', 'URL de video incoherente: ' + channel['nombre']
        else:
            assert parts.path.endswith('/live') and not parts.query, 'Enlace YouTube no permanente'
        assert 'manifest.googlevideo.com' not in json.dumps(channel)
        # Lista Clásica YT: el channel_id es opcional (pendiente) pero, si está, debe ser válido.
        cid = channel.get('channel_id', '')
        assert cid == '' or re.fullmatch(r'UC[A-Za-z0-9_-]{22}', cid), 'channel_id inválido: ' + channel['nombre']
        assert channel.get('horario', 'programado') in {'24h', 'programado'}, 'Horario inválido: ' + channel['nombre']
    youtube_listos = [c for c in youtube if c.get('channel_id') or c.get('video_id')]
    ids_canal = [c['channel_id'] for c in youtube_listos if c.get('channel_id')]
    assert len(set(ids_canal)) == len(ids_canal), 'channel_id repetido'
    assert all(c.get('logo') for c in youtube_listos), 'Canal YouTube publicado sin logo'
    categorias = __import__('collections').Counter(c['categoria'] for c in youtube_listos)
    assert all(n >= 2 for n in categorias.values()), f'Categoría YouTube con un solo canal: {categorias}'

    for filename in ('lista_clasica.m3u', 'lista_clasica_youtube.m3u'):
        content = (ROOT / filename).read_text(encoding='utf-8')
        assert content.startswith('#EXTM3U\n'), 'Encabezado M3U inválido'
        assert 'manifest.googlevideo.com' not in content
        assert 'access_token=' not in content and 'expire/' not in content
        expected = len({c['url'] for c in all_hls}) if filename == 'lista_clasica.m3u' else len(youtube_listos)
        assert content.count('#EXTINF:') == expected, 'Cantidad incorrecta de canales'
        if filename == 'lista_clasica.m3u':
            assert content == build({'canales': all_hls}), 'La lista publicada difiere de sus fuentes'
            anexo = {c['extinf'] for c in all_hls if 'extinf' in c}
            etiquetas = [line for line in content.splitlines() if line.startswith('#EXTINF:')]
            assert all(etiquetas.count(line) == 1 for line in anexo), 'Se perdió una entrada manual'
            ordenadas = [line for line in etiquetas if line not in anexo]
            groups = [re.search(r'group-title="([^"]+)"', line)[1] for line in ordenadas]
            assert set(groups) <= set(CATEGORIES), 'Categoría temática inválida'
            assert [CATEGORIES.index(x) for x in groups] == sorted(CATEGORIES.index(x) for x in groups), 'Orden temático inválido'
            assert 'group-title="Argentina YT"' not in content, 'Fuentes YouTube dentro del reproductor HLS'
            assert 'youtube.com/' not in content and 'youtu.be/' not in content, 'Enlace YouTube no reproducible en V62'
            assert 'Mundo TV /' not in content
            urls_m3u = {line.strip() for line in content.splitlines() if line.startswith(('https://', 'http://'))}
            assert urls_m3u == {c['url'] for c in all_hls}, 'Falta o sobra una URL HLS'
            seen_urls = set()
            logo_expected = 0
            for c in all_hls:
                if c['url'] in seen_urls:
                    continue
                seen_urls.add(c['url'])
                logo_expected += bool(c.get('logo'))
            assert content.count('tvg-logo="') == logo_expected, 'Se perdieron logos HLS'
        else:
            assert all((f"https://www.youtube.com/channel/{c['channel_id']}/live" if c.get('channel_id')
                        else f"https://www.youtube.com/watch?v={c['video_id']}") in content
                       for c in youtube_listos), 'Lista YouTube incompleta'
            assert content.count('tvfull-player="youtube"') == len(youtube_listos), 'Falta marca de reproductor YouTube'
            assert '.m3u8' not in content, 'La Lista Clásica YT no debe contener HLS'

    print(f'OK: {len({c["url"] for c in all_hls})} canales en Lista Clásica y {len(youtube_listos)} en YouTube.')
    print('Advertencia: pruebas estructurales, no certificación de disponibilidad.')


if __name__ == '__main__':
    main()
