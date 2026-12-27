"""Reusable TLS material for one explicitly approved endpoint. Never export secrets."""
import os
import ssl


def binding(old, endpoint, upload):
    old=old or {}
    kept=old if old.get('endpoint')==endpoint else {}
    if upload.get('clear'):
        kept={}
    ca=upload.get('ca') or kept.get('ca','')
    cert,key=upload.get('cert'),upload.get('key')
    if bool(cert)!=bool(key):
        raise ValueError('pair')
    if not cert:
        cert,key=kept.get('cert',''),kept.get('key','')
    for value in (ca,cert):
        if value and ('PRIVATE KEY' in value or not value.strip().startswith('-----BEGIN CERTIFICATE-----')):
            raise ValueError('pem')
    if key and ('PRIVATE KEY-----' not in key or 'ENCRYPTED' in key):
        raise ValueError('pem')
    return dict(endpoint=endpoint,ca=ca,cert=cert,key=key)


def context(material):
    ctx=ssl.create_default_context(cadata=material.get('ca') or None)
    if material.get('cert'):
        # OpenSSL requires a file path for client keys. Use anonymous RAM files on Linux.
        for_cert=[]
        try:
            for field in ('cert','key'):
                fd=os.memfd_create('tls')
                for_cert.append(fd)
                with os.fdopen(fd,'wb',closefd=False) as out:
                    out.write(material[field].encode('ascii'))
                os.lseek(fd,0,0)
            ctx.load_cert_chain(*('/proc/self/fd/'+str(i) for i in for_cert),password=b'')
        finally:
            for fd in for_cert:
                os.close(fd)
    return ctx


def diagnosis(exc):
    if isinstance(exc,ssl.SSLCertVerificationError):
        return 'vHost' if exc.verify_code in (62,64) else 'vTrust'
    if isinstance(exc,ssl.SSLError):
        if 'CERTIFICATE_REQUIRED' in str(exc):
            return 'vClient'
        return 'vTLS'
    if isinstance(exc,ValueError) and str(exc) in ('pair','pem'):
        return 'vPair'
