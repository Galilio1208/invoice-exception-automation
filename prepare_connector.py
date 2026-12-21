"""Print an unsigned HTTPS connector draft for administrator review. No network calls."""
import argparse
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent


def prepare(host):
    if (len(host) > 253 or '.' not in host or host.lower().endswith('.localhost')
            or not re.fullmatch('[A-Za-z]{2,63}', host.split('.')[-1])
            or any(not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', part)
                   for part in host.split('.'))):
        raise ValueError('Use a DNS host name without a scheme, port, path or credentials')
    spec = json.loads((ROOT / 'connector.swagger.json').read_text(encoding='utf-8'))
    spec.update(host=host.lower(), schemes=['https'])
    spec['info']['description'] = (
        'Sandbox draft. Configure delegated authentication and a trusted identity adapter before use.')
    for path in spec['paths'].values():
        for operation in path.values():
            operation['parameters'] = [p for p in operation['parameters']
                                       if p['name'].lower() != 'x-demo-actor']
    spec['definitions']['Invoice']['properties']['cents']['maximum'] = 10**9
    spec['definitions']['Decision']['properties']['note'].update(minLength=3, maxLength=240)
    return spec


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('host')
    print(json.dumps(prepare(cli.parse_args().host), indent=2))
