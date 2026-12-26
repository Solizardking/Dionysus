//! Raydium cp-swap's own exact-out curve, one case per input line, and the way back.
//!
//! `CurveCalculator::swap_base_output` and `swap_base_input` are called from Raydium's crate at the
//! commit pinned in sdk/raydium-cpmm-reference/Cargo.toml. The checks around them are private to the
//! instructions, so they are repeated here in the instruction's order, for mints without a transfer
//! fee. Exact-out: the output must be above zero, a missing result is ZeroTradingTokens, the input
//! must fit u64, be above zero and be at most the maximum, and the product must not fall.
//!
//! In:  x y out trade_rate creator_rate protocol_rate fund_rate creator_on_input maximum
//! Out: ok input trade_fee protocol_fee fund_fee creator_fee new_input_vault new_output_vault back less
//!      or: err zero-asked | no-result | zero-input | slippage | product | panic
//!
//! `back` is what the exact-in swap pays for `input`, and `less` what it pays for `input - 1`.
//! Both are 0 when that swap refuses.
use raydium_cp_swap::curve::CurveCalculator;
use std::io::{self, BufRead, BufWriter, Write};
use std::panic::catch_unwind;

fn exact_in(v: &[u64], gross: u64) -> u64 {
    catch_unwind(|| {
        CurveCalculator::swap_base_input(
            gross.into(), v[0].into(), v[1].into(), v[3], v[4], v[5], v[6], v[7] == 1,
        )
        .map_or(0, |r| u64::try_from(r.output_amount).unwrap())
    })
    .unwrap_or(0)
}

fn quote(v: &[u64]) -> String {
    let (x, y, out, maximum) = (v[0], v[1], v[2], v[8]);
    if out == 0 {
        return "err zero-asked".into();
    }
    let result = catch_unwind(|| {
        CurveCalculator::swap_base_output(
            out.into(), x.into(), y.into(), v[3], v[4], v[5], v[6], v[7] == 1,
        )
        .map(|r| {
            let grew = r.new_input_vault_amount.checked_mul(r.new_output_vault_amount).unwrap()
                >= u128::from(x) * u128::from(y);
            (u64::try_from(r.input_amount).unwrap(), grew, r)
        })
    });
    match result {
        Err(_) => "err panic".into(),
        Ok(None) => "err no-result".into(),
        Ok(Some((0, _, _))) => "err zero-input".into(),
        Ok(Some((input, _, _))) if input > maximum => "err slippage".into(),
        Ok(Some((_, false, _))) => "err product".into(),
        Ok(Some((input, _, r))) => format!(
            "ok {input} {} {} {} {} {} {} {} {}",
            r.trade_fee, r.protocol_fee, r.fund_fee, r.creator_fee,
            r.new_input_vault_amount, r.new_output_vault_amount,
            exact_in(v, input), exact_in(v, input - 1)
        ),
    }
}

fn main() -> io::Result<()> {
    std::panic::set_hook(Box::new(|_| {}));
    let mut out = BufWriter::new(io::stdout().lock());
    for line in io::stdin().lock().lines() {
        let line = line?;
        let words: Vec<u64> = line.split_whitespace().map(|w| w.parse().expect("u64")).collect();
        assert!(words.len() == 9 && words[7] <= 1, "expected nine words: {line}");
        writeln!(out, "{}", quote(&words))?;
    }
    Ok(())
}
