use std::io::{self, BufRead, Write};

fn main() {
    let stdin = io::stdin();
    let stdout = io::stdout();
    let mut out = io::BufWriter::new(stdout.lock());
    for line in stdin.lock().lines() {
        let line = line.unwrap();
        let parts: Vec<&str> = line.trim().split_whitespace().collect();
        if parts.is_empty() { continue; }
        let name = parts[0];
        let x: u64 = parts[1].parse().unwrap();
        let y: u64 = if parts.len() > 2 { parts[2].parse().unwrap() } else { 0 };
        let res: u64 = match name {
            "fabsf" => libm::fabsf(f32::from_bits(x as u32)).to_bits() as u64,
            "fabs" => libm::fabs(f64::from_bits(x)).to_bits(),
            "copysignf" => libm::copysignf(f32::from_bits(x as u32), f32::from_bits(y as u32)).to_bits() as u64,
            "copysign" => libm::copysign(f64::from_bits(x), f64::from_bits(y)).to_bits(),
            "fminf" => libm::fminf(f32::from_bits(x as u32), f32::from_bits(y as u32)).to_bits() as u64,
            "fmin" => libm::fmin(f64::from_bits(x), f64::from_bits(y)).to_bits(),
            "fmaxf" => libm::fmaxf(f32::from_bits(x as u32), f32::from_bits(y as u32)).to_bits() as u64,
            "fmax" => libm::fmax(f64::from_bits(x), f64::from_bits(y)).to_bits(),
            "fminimumf" => libm::fminimumf(f32::from_bits(x as u32), f32::from_bits(y as u32)).to_bits() as u64,
            "fminimum" => libm::fminimum(f64::from_bits(x), f64::from_bits(y)).to_bits(),
            "fmaximumf" => libm::fmaximumf(f32::from_bits(x as u32), f32::from_bits(y as u32)).to_bits() as u64,
            "fmaximum" => libm::fmaximum(f64::from_bits(x), f64::from_bits(y)).to_bits(),
            "fminimum_numf" => libm::fminimum_numf(f32::from_bits(x as u32), f32::from_bits(y as u32)).to_bits() as u64,
            "fminimum_num" => libm::fminimum_num(f64::from_bits(x), f64::from_bits(y)).to_bits(),
            "fmaximum_numf" => libm::fmaximum_numf(f32::from_bits(x as u32), f32::from_bits(y as u32)).to_bits() as u64,
            "fmaximum_num" => libm::fmaximum_num(f64::from_bits(x), f64::from_bits(y)).to_bits(),
            "truncf" => libm::truncf(f32::from_bits(x as u32)).to_bits() as u64,
            "trunc" => libm::trunc(f64::from_bits(x)).to_bits(),
            "floorf" => libm::floorf(f32::from_bits(x as u32)).to_bits() as u64,
            "floor" => libm::floor(f64::from_bits(x)).to_bits(),
            "ceilf" => libm::ceilf(f32::from_bits(x as u32)).to_bits() as u64,
            "ceil" => libm::ceil(f64::from_bits(x)).to_bits(),
            "roundf" => libm::roundf(f32::from_bits(x as u32)).to_bits() as u64,
            "round" => libm::round(f64::from_bits(x)).to_bits(),
            "roundevenf" => libm::roundevenf(f32::from_bits(x as u32)).to_bits() as u64,
            "roundeven" => libm::roundeven(f64::from_bits(x)).to_bits(),
            "rintf" => libm::rintf(f32::from_bits(x as u32)).to_bits() as u64,
            "rint" => libm::rint(f64::from_bits(x)).to_bits(),
            "nextafterf" => libm::nextafterf(f32::from_bits(x as u32), f32::from_bits(y as u32)).to_bits() as u64,
            "nextafter" => libm::nextafter(f64::from_bits(x), f64::from_bits(y)).to_bits(),
            _ => panic!("unknown fn {}", name),
        };
        writeln!(out, "{}", res).unwrap();
    }
}
