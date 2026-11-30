//! Имя устройства: владелец волн client-tools и имя ключа доступа на платформе.

use crate::brand;

/// Лимит имени устройства на сервере (`device_name`, 120 символов).
const DEVICE_NAME_MAX_CHARS: usize = 120;

pub fn device_name() -> String {
    let host = gethostname::gethostname();
    let full = format!(
        "{} · {} · {}",
        brand::PRODUCT_NAME,
        std::env::consts::OS,
        host.to_string_lossy()
    );
    full.chars().take(DEVICE_NAME_MAX_CHARS).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn device_name_names_product_and_os() {
        let name = device_name();
        assert!(name.starts_with(brand::PRODUCT_NAME));
        assert!(name.contains(std::env::consts::OS));
        assert!(name.chars().count() <= DEVICE_NAME_MAX_CHARS);
    }
}
