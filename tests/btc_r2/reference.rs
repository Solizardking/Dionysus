//! Line protocol for replay.py. CompactSize encode/decode comes from the
//! pinned rust-bitcoin `bitcoin-consensus-encoding` crate; fixed-width
//! little-endian bytes come from std `to_le_bytes`/`from_le_bytes`.
//! Protocol (one request per line, one response per line):
//!   compact <u64>            -> <hex>
//!   compact-decode <hex|->   -> <value> or ERR
//!   le <width> <u64>         -> <hex> or ERR (value too wide)
//!   le-decode <width> <hex|-> -> <value> or ERR
//! Decoding is exact-consumption: trailing bytes are an error.
use bitcoin_consensus_encoding::{
    decode_from_slice_with_decoder, CompactSizeEncoder, CompactSizeU64Decoder, Encoder,
    ExactSizeEncoder,
};
use std::io::{self, BufRead};

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

fn unhex(s: &str) -> Option<Vec<u8>> {
    if s == "-" {
        return Some(Vec::new());
    }
    if s.len() % 2 != 0 {
        return None;
    }
    (0..s.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&s[i..i + 2], 16).ok())
        .collect()
}

fn compact_encode(value: u64) -> String {
    let mut enc = CompactSizeEncoder::new_u64(value);
    let mut out = Vec::with_capacity(enc.len());
    loop {
        out.extend_from_slice(enc.current_chunk());
        match enc.advance() {
            bitcoin_consensus_encoding::EncoderStatus::Finished => break,
            bitcoin_consensus_encoding::EncoderStatus::HasMore => {}
        }
    }
    hex(&out)
}

fn compact_decode(bytes: &[u8]) -> Option<u64> {
    decode_from_slice_with_decoder::<CompactSizeU64Decoder>(bytes).ok()
}

fn le_encode(width: usize, value: u64) -> Option<String> {
    let bytes: Vec<u8> = match width {
        2 => u16::try_from(value).ok()?.to_le_bytes().to_vec(),
        4 => u32::try_from(value).ok()?.to_le_bytes().to_vec(),
        8 => value.to_le_bytes().to_vec(),
        _ => return None,
    };
    Some(hex(&bytes))
}

fn le_decode(width: usize, bytes: &[u8]) -> Option<u64> {
    if bytes.len() != width {
        return None;
    }
    match width {
        2 => Some(u16::from_le_bytes(bytes.try_into().ok()?) as u64),
        4 => Some(u32::from_le_bytes(bytes.try_into().ok()?) as u64),
        8 => Some(u64::from_le_bytes(bytes.try_into().ok()?)),
        _ => None,
    }
}

fn main() {
    for line in io::stdin().lock().lines() {
        let line = line.expect("fixture");
        let fields: Vec<_> = line.split_ascii_whitespace().collect();
        let out = match fields.as_slice() {
            ["compact", v] => compact_encode(v.parse().expect("u64 fixture")),
            ["compact-decode", h] => unhex(h)
                .and_then(|b| compact_decode(&b))
                .map_or_else(|| "ERR".into(), |v| v.to_string()),
            ["le", w, v] => le_encode(
                w.parse().expect("width fixture"),
                v.parse().expect("u64 fixture"),
            )
            .unwrap_or_else(|| "ERR".into()),
            ["le-decode", w, h] => unhex(h)
                .and_then(|b| le_decode(w.parse().expect("width fixture"), &b))
                .map_or_else(|| "ERR".into(), |v| v.to_string()),
            _ => panic!("bad fixture"),
        };
        println!("{out}");
    }
}
