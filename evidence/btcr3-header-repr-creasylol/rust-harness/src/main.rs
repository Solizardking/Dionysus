// BTC-R3 reference harness against pinned rust-bitcoin.
// Inert synthetic header records only: encode/decode round-trip, no
// validation, consensus, wallet, signing, or network behaviour.
use bitcoin_consensus_encoding::{decode_from_slice, encode_to_vec, CompactSizeEncoder, Encoder};
use bitcoin_primitives::block::{Header, Version};
use bitcoin_primitives::merkle_tree::TxMerkleNode;
use bitcoin_primitives::{BlockHash, BlockTime, CompactTarget};
use std::io::{self, BufRead};

fn unhex(s: &str) -> Vec<u8> {
    (0..s.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&s[i..i + 2], 16).expect("hex"))
        .collect()
}

fn hex(b: &[u8]) -> String {
    b.iter().map(|x| format!("{x:02x}")).collect()
}

fn main() {
    let stdin = io::stdin();
    for line in stdin.lock().lines() {
        let line = line.expect("stdin");
        let p: Vec<&str> = line.split_whitespace().collect();
        match p[0] {
            "H" => {
                let version_bits: u32 = p[1].parse().expect("version");
                let prev: [u8; 32] = unhex(p[2]).try_into().expect("prev 32");
                let merkle: [u8; 32] = unhex(p[3]).try_into().expect("merkle 32");
                let header = Header {
                    version: Version::from_consensus(version_bits as i32),
                    prev_blockhash: BlockHash::from_byte_array(prev),
                    merkle_root: TxMerkleNode::from_byte_array(merkle),
                    time: BlockTime::from_u32(p[4].parse().expect("time")),
                    bits: CompactTarget::from_consensus(p[5].parse().expect("bits")),
                    nonce: p[6].parse().expect("nonce"),
                };
                let encoded = encode_to_vec(&header);
                let decoded: Header =
                    decode_from_slice(&encoded).expect("own encoding must decode");
                assert_eq!(decoded, header);
                println!(
                    "H {} {} {} {} {} {} {}",
                    hex(&encoded),
                    decoded.version.to_consensus() as u32,
                    hex(&decoded.prev_blockhash.to_byte_array()),
                    hex(&decoded.merkle_root.to_byte_array()),
                    decoded.time.to_u32(),
                    decoded.bits.to_consensus_u32(),
                    decoded.nonce
                );
            }
            "C" => {
                let value: u64 = p[1].parse().expect("compact value");
                let enc = CompactSizeEncoder::new_u64(value);
                println!("C {}", hex(enc.current_chunk()));
            }
            "T" => {
                // Truncated / oversized header bytes must be refused.
                let bytes = unhex(p[1]);
                match decode_from_slice::<Header>(&bytes) {
                    Ok(_) => println!("T ok"),
                    Err(_) => println!("T err"),
                }
            }
            other => panic!("unknown op {other}"),
        }
    }
}
