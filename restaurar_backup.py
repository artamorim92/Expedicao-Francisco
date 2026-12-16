"""Offline only: python restaurar_backup.py BACKUP DESTINO AMBIENTE.
Creates a new database, never overwrites. Stop writes and reconcile with MP before switching.
"""
import argparse, sqlite3, os
from pathlib import Path

def restore(source, target, mode):
    source, target = Path(source).resolve(), Path(target).resolve()
    if not source.is_file() or target.exists():
        raise ValueError('Origem inexistente ou destino já existe. Nada foi sobrescrito.')
    if not target.name.startswith('expedicao-'+mode):
        raise ValueError('O nome do destino deve começar por expedicao-'+mode)
    with sqlite3.connect(source.as_uri()+'?mode=ro', uri=True) as src:
        if src.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Backup corrompido.')
        meta=src.execute('SELECT mode,created,version FROM backup_metadata').fetchall()
        if len(meta)!=1 or meta[0][0]!=mode or meta[0][2]!=23:raise ValueError('Ambiente ou versão incompatível.')
        tables={r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'state','orders','sessions','attempts'}.issubset(tables):raise ValueError('Backup incompleto.')
        fd=os.open(target,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
        try:
            with sqlite3.connect(target) as dst:
                src.backup(dst);dst.execute('DELETE FROM sessions');dst.execute('DELETE FROM attempts');dst.commit()
                if dst.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Cópia inválida.')
            return meta[0]
        except BaseException:
            target.unlink(missing_ok=True);raise
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('backup');p.add_argument('destino');p.add_argument('ambiente',choices=['demo','mp_test','mp_live']);a=p.parse_args()
    print('Cópia recuperada:',restore(a.backup,a.destino,a.ambiente))
