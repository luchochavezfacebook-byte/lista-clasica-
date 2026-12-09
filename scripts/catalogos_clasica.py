"""Fuentes de Lista Clásica y ediciones manuales conservadas al publicar."""
import ipaddress
import json
import re
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

ROOT = Path(__file__).resolve().parents[1]
CATALOGOS = (
    'fuentes.json', 'fuentes_mundotv.json', 'fuentes_populares_2026.json',
    'fuentes_noviembre_2026.json', 'fuentes_netvideo_2026.json',
    'fuentes_tvplay_es_2026.json', 'fuentes_regionales_20261123.json',
    'fuentes_fast_playtv_20261123.json', 'fuentes_deportes_prueba_20261123.json',
    'fuentes_usuario_argentina_20261123.json',
)
DOMINIOS_HTTP_FLOW = {'arcast.net:1935', 'www.coninfo.net:1935', 'streamyes.alsolnet.com', 'streamlov.alsolnet.com'}
PARAMETROS_TEMPORALES = {'access_token', 'token', 'sig', 'signature', 'expire', 'sid', 'uid'}


def leer(nombre):
    return json.loads((ROOT / nombre).read_text(encoding='utf-8'))


def urls_de(canal):
    return [canal['url'], *(b['url'] for b in canal.get('backups', []))]


def cargar_canales():
    ediciones = leer('ediciones_lista_clasica.json')
    flow = leer('fuentes_flow_historico.json')
    omitidos = set(ediciones['omitidos'])
    anteriores_sin_extension = set(ediciones['urls_sin_extension_anteriores'])
    canales = []
    for archivo in CATALOGOS:
        for canal in leer(archivo)['canales']:
            identificador = canal['tvg_id']
            if identificador in omitidos:
                continue
            ajustes = ediciones['cambios'].get(identificador)
            if ajustes:
                canal.update(ajustes)
                canal['_ediciones_publicadas'] = set(urls_de(canal))
                canal['_sin_extension'] = anteriores_sin_extension.intersection(urls_de(canal))
            canales.append(dict(canal, archivo=archivo))
    for canal in ediciones['anexo']:
        if canal['tvg_id'] in omitidos:
            continue
        # Este anexo ya se publicaba con etiquetas de guía propias y en este orden.
        etiqueta = canal['extinf']
        if not etiqueta.startswith('#EXTINF:-1 ') or any(c in etiqueta for c in '\r\n'):
            raise ValueError('Etiqueta M3U manual inválida')
        logo = re.search(r'tvg-logo="([^"]*)"', etiqueta)
        pais = 'Argentina' if '| AR' in etiqueta else 'Sin identificar'
        canales.append(dict(canal, pais=pais, categoria=pais+' TV', logo=logo[1] if logo else '',
                            archivo='ediciones_lista_clasica.json', _ediciones_publicadas={canal['url']}))
    for canal in flow['canales']:
        if canal['tvg_id'] in omitidos:
            continue
        canales.append(dict(canal, archivo='fuentes_flow_historico.json', _flow=set(urls_de(canal))))
    por_id = {c['tvg_id']: c for c in canales}
    ocupadas = {u for c in canales for u in urls_de(c)}
    for identificador, respaldos in flow['respaldos_por_id'].items():
        if identificador not in por_id:
            continue  # Canal omitido: sus respaldos tampoco se publican.
        canal = por_id[identificador]
        for respaldo in respaldos:
            url = respaldo['url']
            if url not in ocupadas:
                canal.setdefault('backups', []).append(respaldo)
                canal.setdefault('_flow', set()).add(url)
                ocupadas.add(url)
    return canales


def url_hls_valida(url, canal, *, respaldo=False):
    p = urlsplit(url)
    if (not p.hostname or p.username is not None or p.password is not None or
            p.hostname == 'manifest.googlevideo.com' or re.search(r'[\r\n]', url)):
        return False
    if PARAMETROS_TEMPORALES.intersection(k.lower() for k, _ in parse_qsl(p.query, keep_blank_values=True)):
        return False
    if not p.path.lower().endswith('.m3u8') and url not in canal.get('_sin_extension', ()):
        return False
    if p.scheme == 'https':
        return True
    if p.scheme != 'http':
        return False
    if (not respaldo and p.hostname == '200.80.230.125' and p.port == 5056 and
            re.fullmatch(r'/Live/[0-9a-f]{32}/[A-Za-z0-9_-]+\.playlist\.m3u8', p.path, re.I)):
        return True
    try:
        ip_publica = ipaddress.ip_address(p.hostname).is_global
    except ValueError:
        ip_publica = False
    if url in canal.get('_ediciones_publicadas', ()):
        return ip_publica
    if p.query:
        return False
    if url in canal.get('_flow', ()):
        return ip_publica or p.netloc in DOMINIOS_HTTP_FLOW
    return ip_publica and canal.get('origen') == 'catalogo_usuario_20261123'
