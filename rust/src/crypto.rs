// Copyright 2026 Roy Woods
//! Fernet-compatible field encryption (AES-128-CBC + HMAC-SHA256) and HMAC fingerprints.
use crate::error::ApiError;
use aes::Aes128;
use base64::engine::general_purpose::URL_SAFE;
use base64::Engine;
use cbc::cipher::{block_padding::Pkcs7, BlockDecryptMut, BlockEncryptMut, KeyIvInit};
use hmac::{Hmac, Mac};
use rand::RngCore;
use sha2::{Digest, Sha256};

type Aes128CbcEnc = cbc::Encryptor<Aes128>;
type Aes128CbcDec = cbc::Decryptor<Aes128>;
type HmacSha256 = Hmac<Sha256>;

#[derive(Clone)]
pub struct FieldCipher {
    keys: Vec<[u8; 32]>,
    fingerprint_key: Vec<u8>,
}

impl FieldCipher {
    pub fn new(keys: &[String], fingerprint_key: &str) -> Result<Self, ApiError> {
        if keys.is_empty() {
            return Err(ApiError::Internal(
                "At least one encryption key is required".into(),
            ));
        }
        if fingerprint_key.is_empty() {
            return Err(ApiError::Internal("Fingerprint key is required".into()));
        }
        let mut parsed = Vec::new();
        for key in keys {
            parsed.push(decode_fernet_key(key)?);
        }
        Ok(Self {
            keys: parsed,
            fingerprint_key: fingerprint_key.as_bytes().to_vec(),
        })
    }

    pub fn ephemeral() -> Self {
        let mut raw = [0u8; 32];
        rand::thread_rng().fill_bytes(&mut raw);
        let key = URL_SAFE.encode(raw);
        let mut fp = [0u8; 32];
        rand::thread_rng().fill_bytes(&mut fp);
        Self::new(&[key], &hex::encode(fp)).expect("ephemeral keys")
    }

    pub fn encrypt(&self, plaintext: &str) -> Result<Vec<u8>, ApiError> {
        let key = self.keys[0];
        let signing = &key[..16];
        let enc = &key[16..];
        let mut iv = [0u8; 16];
        rand::thread_rng().fill_bytes(&mut iv);
        let ts = crate::clock::utcnow().unix_timestamp() as u64;
        let mut body = Vec::new();
        body.push(0x80);
        body.extend_from_slice(&ts.to_be_bytes());
        body.extend_from_slice(&iv);
        let cipher = Aes128CbcEnc::new_from_slices(enc, &iv)
            .map_err(|e| ApiError::Internal(e.to_string()))?;
        let ct = cipher.encrypt_padded_vec_mut::<Pkcs7>(plaintext.as_bytes());
        body.extend_from_slice(&ct);
        let mut mac = <HmacSha256 as Mac>::new_from_slice(signing)
            .map_err(|e| ApiError::Internal(e.to_string()))?;
        mac.update(&body);
        body.extend_from_slice(&mac.finalize().into_bytes());
        Ok(URL_SAFE.encode(body).into_bytes())
    }

    pub fn decrypt(&self, token: &[u8]) -> Result<String, ApiError> {
        let raw = URL_SAFE
            .decode(token)
            .map_err(|_| ApiError::Internal("Unable to decrypt field".into()))?;
        if raw.len() < 1 + 8 + 16 + 32 || raw[0] != 0x80 {
            return Err(ApiError::Internal("Unable to decrypt field".into()));
        }
        let (body, tag) = raw.split_at(raw.len() - 32);
        for key in &self.keys {
            let signing = &key[..16];
            let enc = &key[16..];
            let mut mac = <HmacSha256 as Mac>::new_from_slice(signing)
                .map_err(|e| ApiError::Internal(e.to_string()))?;
            mac.update(body);
            if mac.verify_slice(tag).is_err() {
                continue;
            }
            let iv = &body[9..25];
            let ct = &body[25..];
            let cipher = Aes128CbcDec::new_from_slices(enc, iv)
                .map_err(|e| ApiError::Internal(e.to_string()))?;
            let pt = cipher
                .decrypt_padded_vec_mut::<Pkcs7>(ct)
                .map_err(|_| ApiError::Internal("Unable to decrypt field".into()))?;
            return String::from_utf8(pt)
                .map_err(|_| ApiError::Internal("Unable to decrypt field".into()));
        }
        Err(ApiError::Internal("Unable to decrypt field".into()))
    }

    pub fn fingerprint(&self, canonical: &str) -> String {
        let mut mac = <HmacSha256 as Mac>::new_from_slice(&self.fingerprint_key)
            .expect("HMAC accepts any key length");
        mac.update(canonical.as_bytes());
        hex::encode(mac.finalize().into_bytes())
    }
}

fn decode_fernet_key(key: &str) -> Result<[u8; 32], ApiError> {
    let raw = URL_SAFE
        .decode(key.as_bytes())
        .map_err(|_| ApiError::Internal("invalid Fernet key".into()))?;
    raw.try_into()
        .map_err(|_| ApiError::Internal("invalid Fernet key length".into()))
}

pub fn sha256_hex(data: &[u8]) -> String {
    hex::encode(Sha256::digest(data))
}

pub fn canonical_json(value: &serde_json::Value) -> String {
    // Match Python json.dumps(..., sort_keys=True, separators=(",", ":")).
    match value {
        serde_json::Value::Object(map) => {
            let mut keys: Vec<_> = map.keys().cloned().collect();
            keys.sort();
            let parts: Vec<String> = keys
                .iter()
                .map(|k| {
                    format!(
                        "{}:{}",
                        serde_json::to_string(k).unwrap_or_default(),
                        canonical_json(&map[k])
                    )
                })
                .collect();
            format!("{{{}}}", parts.join(","))
        }
        serde_json::Value::Array(items) => {
            let parts: Vec<String> = items.iter().map(canonical_json).collect();
            format!("[{}]", parts.join(","))
        }
        other => serde_json::to_string(other).unwrap_or_else(|_| "null".into()),
    }
}
