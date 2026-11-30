//! Режим подтверждений и правило «нужна ли карточка» — одна семантика для окна и IDE-агента.
//! Режим живёт в памяти процесса: перезапуск возвращает `Ask`.

use serde::{Deserialize, Serialize};

use crate::contract::ConfirmationFloor;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
#[cfg_attr(test, derive(ts_rs::TS), ts(export))]
pub enum PermissionMode {
    /// Подтверждать всё пишущее и исполняющее.
    Ask,
    /// Правки файлов без карточки, shell и удаление — с карточкой.
    AutoEdit,
    /// Без карточек до конца сессии приложения.
    AllowAll,
}

impl PermissionMode {
    pub const ALL: [PermissionMode; 3] = [Self::Ask, Self::AutoEdit, Self::AllowAll];

    pub fn as_str(self) -> &'static str {
        match self {
            Self::Ask => "ask",
            Self::AutoEdit => "auto_edit",
            Self::AllowAll => "allow_all",
        }
    }

    pub fn parse(mode: &str) -> Result<Self, String> {
        Self::ALL
            .into_iter()
            .find(|candidate| candidate.as_str() == mode)
            .ok_or_else(|| format!("unknown permission mode: {mode}"))
    }
}

/// Карточка нужна по уровню инструмента из каталога платформы и режиму пользователя.
pub fn requires_confirmation(floor: ConfirmationFloor, mode: PermissionMode) -> bool {
    match (mode, floor) {
        (PermissionMode::AllowAll, _) | (_, ConfirmationFloor::None) => false,
        (_, ConfirmationFloor::Approval) => true,
        (PermissionMode::Ask, ConfirmationFloor::Preview) => true,
        (PermissionMode::AutoEdit, ConfirmationFloor::Preview) => false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn matrix_follows_floor_and_mode() {
        use ConfirmationFloor::{Approval, None as NoFloor, Preview};
        use PermissionMode::{AllowAll, Ask, AutoEdit};
        assert!(requires_confirmation(Preview, Ask));
        assert!(requires_confirmation(Approval, Ask));
        assert!(!requires_confirmation(NoFloor, Ask));
        assert!(!requires_confirmation(Preview, AutoEdit));
        assert!(requires_confirmation(Approval, AutoEdit));
        assert!(!requires_confirmation(Approval, AllowAll));
    }

    #[test]
    fn mode_names_roundtrip() {
        for mode in PermissionMode::ALL {
            assert_eq!(PermissionMode::parse(mode.as_str()).unwrap(), mode);
        }
        assert!(PermissionMode::parse("yolo").is_err());
    }
}
