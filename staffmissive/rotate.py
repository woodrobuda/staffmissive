"""Re-encrypt all encrypted fields with the newest key: python -m staffmissive.rotate"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .crypto import FieldCipher
from .models import ConditionFlag, Message, MessageThread, Observation, PathwayRelease, Response


def rotate_all(db: Session, cipher: FieldCipher, batch: int = 500) -> int:
    n = 0
    for model, col in (
        (Message, "body_ciphertext"),
        (MessageThread, "subject_ciphertext"),
        (Response, "answers_ciphertext"),
        (Observation, "value_ciphertext"),
        (ConditionFlag, "reason_ciphertext"),
        (PathwayRelease, "message_ciphertext"),
    ):
        last = 0
        while True:
            pk = model.id
            rows = db.scalars(select(model).where(pk > last).order_by(pk).limit(batch)).all()
            if not rows:
                break
            for r in rows:
                tok = getattr(r, col)
                if tok:
                    setattr(r, col, cipher.rotate(tok))
                    n += 1
                last = r.id  # type: ignore[attr-defined]
            db.commit()
    return n


if __name__ == "__main__":  # pragma: no cover
    from .config import get_settings
    from .db import Database

    s = get_settings()
    c = FieldCipher(s.encryption_keys, s.staffmissive_fingerprint_key)
    with Database(s.staffmissive_database_url).SessionLocal() as session:
        print(f"rotated {rotate_all(session, c)} fields")
