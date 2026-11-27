use std::collections::HashMap;
use std::sync::{Mutex, OnceLock};
use std::time::{SystemTime, UNIX_EPOCH};

pub fn session() -> &'static str {
    static ID: OnceLock<String> = OnceLock::new();
    ID.get_or_init(|| format!("{:x}-{:x}", std::process::id(),
        SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_nanos()))
}

pub fn scope() -> &'static str {
    static OWNER: OnceLock<String> = OnceLock::new();
    OWNER.get_or_init(|| std::env::var("NIGHTREIGN_AP_CREDIT_SCOPE").ok()
        .filter(|s| s.len() == 64 && s.bytes().all(|b| b.is_ascii_hexdigit()))
        .unwrap_or_default())
}

type Payments = HashMap<(String, u32), u32>;

fn once(payments: &mut Payments, kind: &str, index: u32, amount: u32, give: impl FnOnce() -> bool)
    -> Option<bool> {
    let key = (kind.to_owned(), index);
    if let Some(previous) = payments.get(&key) {
        return (*previous == amount).then_some(true);
    }
    if !give() {
        return Some(false);
    }
    payments.insert(key, amount);
    Some(true)
}

pub fn apply(kind: &str, index: u32, amount: u32, give: impl FnOnce() -> bool) -> Option<bool> {
    static PAID: OnceLock<Mutex<Payments>> = OnceLock::new();
    let mut paid = PAID.get_or_init(Default::default).lock().ok()?;
    once(&mut paid, kind, index, amount, give)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn retry_failed_or_already_delivered_credit() {
        let mut p = Payments::new();
        assert_eq!(once(&mut p, "murk", 1, 500, || false), Some(false));
        assert_eq!(once(&mut p, "murk", 1, 500, || true), Some(true));
        assert_eq!(once(&mut p, "murk", 1, 500, || panic!("duplicate payment")), Some(true));
        assert_eq!(once(&mut p, "murk", 1, 300, || panic!("amount changed")), None);
        assert_eq!(once(&mut p, "murk", 2, 500, || true), Some(true));
        assert_eq!(once(&mut p, "earth", 1, 1, || true), Some(true));
        assert_eq!(once(&mut p, "sigil", 1, 1, || true), Some(true));
    }
}
