//! Буферы файлов IDE. Перед обращением к редактору ядро проверяет путь и запрашивает согласие.

use agent_client_protocol as acp;
use linnex_core::contract::{LocalReadArgs, LocalWriteArgs};
use linnex_core::WorkspaceJail;

pub struct IdeExecutor<'a> {
    pub client: &'a dyn acp::Client,
    pub session_id: &'a acp::SessionId,
}

impl IdeExecutor<'_> {
    pub async fn read(&self, jail: &WorkspaceJail, args: &LocalReadArgs) -> Result<String, String> {
        let path = jail
            .resolve(&args.path, true)
            .map_err(|err| err.to_string())?;
        let line = u32::try_from(args.offset)
            .map_err(|_| format!("local_read offset is out of range: {}", args.offset))?;
        let limit = u32::try_from(args.limit)
            .map_err(|_| format!("local_read limit is out of range: {}", args.limit))?;
        let request = acp::ReadTextFileRequest::new(self.session_id.clone(), path)
            .line(line)
            .limit(limit);
        let response = self
            .client
            .read_text_file(request)
            .await
            .map_err(|err| format!("IDE fs/read_text_file: {err}"))?;
        Ok(response.content)
    }

    pub async fn write(
        &self,
        jail: &WorkspaceJail,
        args: &LocalWriteArgs,
    ) -> Result<String, String> {
        let path = jail
            .resolve(&args.path, false)
            .map_err(|err| err.to_string())?;
        let request =
            acp::WriteTextFileRequest::new(self.session_id.clone(), path, args.content.clone());
        self.client
            .write_text_file(request)
            .await
            .map_err(|err| format!("IDE fs/write_text_file: {err}"))?;
        Ok(format!(
            "written {} bytes to {}",
            args.content.len(),
            args.path
        ))
    }
}

#[cfg(test)]
mod tests {
    use std::cell::RefCell;

    use super::*;

    #[derive(Default)]
    struct ScriptedIde {
        calls: RefCell<Vec<String>>,
    }

    #[async_trait::async_trait(?Send)]
    impl acp::Client for ScriptedIde {
        async fn request_permission(
            &self,
            _args: acp::RequestPermissionRequest,
        ) -> acp::Result<acp::RequestPermissionResponse> {
            Err(acp::Error::method_not_found())
        }

        async fn session_notification(&self, _args: acp::SessionNotification) -> acp::Result<()> {
            Ok(())
        }

        async fn write_text_file(
            &self,
            args: acp::WriteTextFileRequest,
        ) -> acp::Result<acp::WriteTextFileResponse> {
            self.calls
                .borrow_mut()
                .push(format!("write {}", args.path.display()));
            Ok(acp::WriteTextFileResponse::new())
        }
    }

    #[tokio::test]
    async fn write_outside_workspace_never_reaches_ide() {
        let ide = ScriptedIde::default();
        let dir = tempfile::tempdir().unwrap();
        let jail = WorkspaceJail::new(dir.path()).unwrap();
        let session_id = acp::SessionId::new("acp-0");
        let executor = IdeExecutor {
            client: &ide,
            session_id: &session_id,
        };
        let escape = LocalWriteArgs {
            path: "../escape.txt".into(),
            content: "x".into(),
        };
        assert!(executor.write(&jail, &escape).await.is_err());
        assert!(ide.calls.borrow().is_empty());
        let inside = LocalWriteArgs {
            path: "notes/a.txt".into(),
            content: "hello".into(),
        };
        assert_eq!(
            executor.write(&jail, &inside).await.unwrap(),
            "written 5 bytes to notes/a.txt"
        );
        assert!(ide.calls.borrow()[0].ends_with("a.txt"));
    }
}
