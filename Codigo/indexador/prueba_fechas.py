#!/usr/bin/env python3
"""Comprueba que fecha_modificacion() devuelve algo distinto de la creacion."""
import sys
from datetime import datetime, timezone

from moodle_ro import MoodleLectura


def fmt(epoch):
    if not epoch:
        return "-"
    return datetime.fromtimestamp(int(epoch), timezone.utc).strftime("%Y-%m-%d %H:%M")


def main():
    ref = sys.argv[1] if len(sys.argv) > 1 else "BDA-2026"
    with MoodleLectura() as m:
        cid = m.resolver_curso(ref)
        if not cid:
            print(f"No encuentro el curso {ref}")
            return 1
        docs = m.documentos(cid)
        print(f"curso {ref} (id {cid}) - {len(docs)} actividades\n")
        print(f"{'tipo':<10} {'cmid':>5}  {'creado':<17} {'modificado':<17} dif")
        print("-" * 62)
        distintas = 0
        for d in docs:
            dif = d["modificado"] != d["added"]
            distintas += dif
            print(f"{d['module_type']:<10} {d['cmid']:>5}  "
                  f"{fmt(d['added']):<17} {fmt(d['modificado']):<17} "
                  f"{'CAMBIADA' if dif else '-'}")
        print(f"\ncon fecha de edicion distinta de la de creacion: "
              f"{distintas}/{len(docs)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
