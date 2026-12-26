//! Runs the Rust generated from the Crust files on the same case lines the reference reads.
//! Writes one file per program: the quote, or "refused". `port` also writes the pool amounts.
#[path = "port.rs"] mod port;
#[path = "fees.rs"] mod fees;
#[path = "creator_fee_rounds_down.rs"] mod creator_fee_rounds_down;
#[path = "swap_rounds_down.rs"] mod swap_rounds_down;
#[path = "input_fee_rounds_down.rs"] mod input_fee_rounds_down;
#[path = "fee_added_on_top.rs"] mod fee_added_on_top;
#[path = "always_adds_one.rs"] mod always_adds_one;
#[path = "zero_rates_accepted.rs"] mod zero_rates_accepted;
use std::{env, fs, path::Path};

type Quote = fn(u64, u64, u64, u64, u64, u64, u64) -> Option<u64>;

fn amounts(v: &[u64]) -> Option<[u64; 5]> {
    let (x, y, out, trade, creator, on_input) = (v[0], v[1], v[2], v[3], v[4], v[7] == 1);
    let fee = fees::trade_fee(x, y, out, trade, creator, on_input)?;
    Some([
        fee,
        fees::fee_share(fee, v[5])?,
        fees::fee_share(fee, v[6])?,
        fees::creator_fee(x, y, out, trade, creator, on_input)?,
        fees::output_reserve_after(y, out, creator, on_input)?,
    ])
}

fn main() {
    let args: Vec<String> = env::args().collect();
    let cases: Vec<Vec<u64>> = fs::read_to_string(&args[1]).unwrap().lines()
        .map(|l| l.split(' ').map(|w| w.parse().unwrap()).collect()).collect();
    let programs: [(&str, Quote); 7] = [
        ("port", port::exact_out),
        ("creator_fee_rounds_down", creator_fee_rounds_down::exact_out),
        ("swap_rounds_down", swap_rounds_down::exact_out),
        ("input_fee_rounds_down", input_fee_rounds_down::exact_out),
        ("fee_added_on_top", fee_added_on_top::exact_out),
        ("always_adds_one", always_adds_one::exact_out),
        ("zero_rates_accepted", zero_rates_accepted::exact_out),
    ];
    for (name, quote) in programs {
        let mut text = String::new();
        for v in &cases {
            match quote(v[0], v[1], v[2], v[3], v[4], v[7], v[8]) {
                None => text.push_str("refused"),
                Some(gross) => {
                    text.push_str(&gross.to_string());
                    if name == "port" {
                        match amounts(v) {
                            Some(a) => a.iter().for_each(|n| text.push_str(&format!(" {n}"))),
                            None => text.push_str(" trap"),
                        }
                    }
                }
            }
            text.push('\n');
        }
        fs::write(Path::new(&args[2]).join(format!("{name}.txt")), text).unwrap();
    }
}
