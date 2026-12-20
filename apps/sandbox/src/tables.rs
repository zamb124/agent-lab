use crate::gateway::{Gateway, field};
use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};

fn create_request(ctx: &Value, args: &Value) -> Result<Value> {
    let scope = field(args, "scope")?;
    ensure!(
        matches!(scope, "flow_asset" | "flow_session"),
        "invalid table scope"
    );
    let original_name = match args["original_name"].as_str() {
        Some(filename) => filename.to_owned(),
        None => format!("{}.sqlite", field(args, "name")?),
    };
    let mut request = json!({
        "original_name":original_name, "scope":scope, "flow_id":field(ctx, "flow_id")?,
        "tables":[{"name":field(args,"table_name")?, "columns":args["columns"]}]
    });
    if scope == "flow_session" {
        request["session_id"] = json!(field(ctx, "session_id")?);
    }
    Ok(request)
}

impl Gateway {
    pub(crate) async fn create_table_file(
        &self,
        ctx: &Value,
        grant: &str,
        args: Value,
        mut state: Value,
    ) -> Result<Value> {
        let mut reply = self
            .domain(
                ctx,
                grant,
                "tables.create_for_flow",
                create_request(ctx, &args)?,
                json!({}),
            )
            .await?;
        let mut created = reply["result"].take();
        let file = created["file"].take();
        let schema = created["schema"].take();
        let result = json!({
            "file_id": field(&file,"file_id")?, "original_name":field(&file,"original_name")?,
            "scope":field(&schema,"scope")?, "schema":schema
        });
        crate::files::attach(&mut state, file)?;
        reply["result"] = result;
        reply["state"] = state;
        Ok(reply)
    }

    pub(crate) async fn table_schema(
        &self,
        ctx: &Value,
        grant: &str,
        args: Value,
        state: Value,
    ) -> Result<Value> {
        let file = field(&args, "file_id")?;
        let mut reply = self
            .domain(
                ctx,
                grant,
                "tables.schema",
                json!({"file_id":file}),
                json!({}),
            )
            .await?;
        let schema = reply["result"]["schema_snapshot"].take();
        let tables = schema["tables"].as_array().context("invalid schema")?;
        let (Some(name), Some(columns)) = (
            args["table_name"].as_str(),
            args["columns"].as_array().filter(|c| !c.is_empty()),
        ) else {
            reply["result"] = schema;
            reply["state"] = state;
            return Ok(reply);
        };
        let (method, request) = if columns.len() == 1 && tables.iter().any(|t| t["name"] == name) {
            let mut column = columns[0].clone();
            ensure!(column.is_object(), "invalid column");
            column["file_id"] = json!(file);
            column["table_name"] = json!(name);
            ("tables.add_column", column)
        } else {
            (
                "tables.create_table",
                json!({"file_id":file,"name":name,"columns":columns}),
            )
        };
        self.domain(ctx, grant, method, request, state).await
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn table_ownership_comes_from_the_signed_context() {
        let ctx = json!({"flow_id":"real", "session_id":"real:ctx"});
        let mut args = json!({"name":"sales","scope":"flow_session","flow_id":"other",
            "session_id":"other:ctx","table_name":"data","columns":[]});
        let body = create_request(&ctx, &args).unwrap();
        assert_eq!(body["original_name"], "sales.sqlite");
        assert_eq!(body["flow_id"], "real");
        assert_eq!(body["session_id"], "real:ctx");
        args["scope"] = json!("flow_asset");
        assert!(
            create_request(&ctx, &args)
                .unwrap()
                .get("session_id")
                .is_none()
        );
        args["scope"] = json!("office_document");
        assert!(create_request(&ctx, &args).is_err());
    }
}
