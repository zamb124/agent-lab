//! Agent arguments and compact results. Worktracker owns persisted state and access checks.
use crate::gateway::{Gateway, field};
use anyhow::{Context, Result, bail, ensure};
use serde_json::{Map, Value, json};

type Args = Map<String, Value>;

fn move_key(args: &mut Args, from: &str, to: &str) {
    if let Some(value) = args.remove(from) {
        args.insert(to.into(), value);
    }
}

fn files(args: &mut Args, state: &Value, input: &str, output: &str) -> Result<()> {
    let ids = args.remove(input).context("missing file selection")?;
    let mut selected = Vec::new();
    for id in ids.as_array().context("invalid file list")? {
        ensure!(
            id.as_str().is_some_and(|s| !s.is_empty()),
            "invalid file id"
        );
        let file = state["files"]
            .as_array()
            .and_then(|files| files.iter().find(|file| file["file_id"] == *id))
            .context("file_id is not attached to the run")?;
        selected.push(file.clone());
    }
    args.insert(output.into(), Value::Array(selected));
    Ok(())
}

fn assignment(ctx: &Value, args: &mut Args, create: bool) -> Result<()> {
    let mode = args.remove("assignee_type").context("missing assignee")?;
    let user = args.remove("assignee_user_id");
    let employee = args.remove("assignee_flow_id");
    let queue = args.remove("assignee_queue_slug");
    let id = |v: Option<Value>| {
        v.filter(|id| id.as_str().is_some_and(|s| !s.trim().is_empty()))
            .context("missing assignee identifier")
    };
    match mode.as_str() {
        Some("self" | "flow_employee") => {
            let flow = if mode == "self" {
                json!(field(ctx, "flow_id")?)
            } else {
                id(employee)?
            };
            args.insert("assignee_flow_id".into(), flow);
            if create && !args.contains_key("kind") {
                args.insert("kind".into(), json!("agent_job"));
            }
        }
        Some("user") => {
            args.insert(
                "assignment".into(),
                json!({"assignee_kind":"users","user_ids":[id(user)?]}),
            );
        }
        Some("unassigned") => {
            args.insert("assignment".into(), json!({"assignee_kind":"unassigned"}));
        }
        Some("queue") => {
            args.insert("assignee_queue_slug".into(), id(queue)?);
        }
        _ => bail!("invalid assignee type"),
    }
    Ok(())
}

fn prepare(ctx: &Value, id: &str, args: &mut Args, state: &Value) -> Result<&'static str> {
    args.retain(|_, v| !v.is_null());
    Ok(match id {
        "work_item_create" => {
            assignment(ctx, args, true)?;
            files(args, state, "attachment_file_ids", "attachments")?;
            "create_manual_task"
        }
        "work_item_assign" => {
            assignment(ctx, args, false)?;
            "reassign"
        }
        "work_item_list" | "work_item_list_mine" => {
            move_key(args, "state_filter", "state");
            if id == "work_item_list_mine" {
                args.insert("assignee_user_id".into(), json!(field(ctx, "user_id")?));
                let include = args
                    .remove("include_terminal")
                    .and_then(|v| v.as_bool())
                    .context("missing terminal filter")?;
                args.insert("exclude_terminal".into(), json!(!include));
            }
            "list"
        }
        "work_item_mine_summary" => "mine_summary",
        "work_item_get" => "get",
        "work_item_update" => "update",
        "work_item_claim" => "claim",
        "work_item_move" => {
            ensure!(
                args.contains_key("item_state") || args.contains_key("board_column_id"),
                "board_column_id or item_state required"
            );
            move_key(args, "item_state", "state");
            "move"
        }
        "work_item_cancel" => "cancel",
        "work_item_complete" => {
            files(args, state, "resolution_file_ids", "resolution_files")?;
            "complete"
        }
        "work_item_add_comment" => "add_comment",
        "work_item_list_comments" => "list_comments",
        "work_queue_list" => "list_queues",
        "work_queue_get_by_slug" => "get_queue_by_slug",
        "work_queue_create" => {
            move_key(args, "work_queue_slug", "slug");
            "create_queue"
        }
        "work_queue_update" => "update_queue",
        "work_queue_list_members" => "list_queue_members",
        "work_queue_add_member" | "work_queue_remove_member" => {
            let user = args.remove("user_id").context("missing member")?;
            args.insert("member".into(), json!({"actor_kind":"user","user_id":user}));
            if id == "work_queue_add_member" {
                "add_queue_member"
            } else {
                "remove_queue_member"
            }
        }
        "work_board_list" => "list_boards",
        "work_board_get" => "get_board",
        "work_board_create" | "work_board_update" => {
            if let Some(columns) = args.get_mut("columns") {
                for col in columns.as_array_mut().context("invalid columns")? {
                    move_key(
                        col.as_object_mut().context("invalid column")?,
                        "item_state",
                        "state",
                    );
                }
            }
            if id == "work_board_create" {
                "create_board"
            } else {
                "update_board"
            }
        }
        _ => bail!("unknown Worktracker tool"),
    })
}

fn project(mut value: Value, keys: &[&str]) -> Result<Value> {
    let obj = value.as_object_mut().context("invalid operation result")?;
    obj.retain(|key, _| keys.contains(&key.as_str()));
    ensure!(
        keys.iter().all(|k| obj.contains_key(*k)),
        "incomplete Worktracker result"
    );
    Ok(value)
}

fn item(value: Value, detail: bool) -> Result<Value> {
    let desc = value["description"]
        .as_str()
        .context("missing description")?;
    let preview = if desc.chars().take(241).count() > 240 {
        format!("{}...", desc.chars().take(237).collect::<String>())
    } else {
        desc.to_owned()
    };
    let mut fields = vec![
        "work_item_id",
        "title",
        "state",
        "kind",
        "priority",
        "due_date",
        "labels",
        "board_id",
        "board_column_id",
        "namespace",
        "blocking",
        "assignment",
    ];
    if detail {
        fields.extend([
            "description",
            "links",
            "variables",
            "attachments",
            "resolution",
            "created_at",
            "updated_at",
        ]);
    }
    let mut result = project(value, &fields)?;
    result["description_preview"] = json!(preview);
    Ok(result)
}
fn queue(value: Value) -> Result<Value> {
    if value["found"] == false {
        return Ok(json!({"found":false}));
    }
    project(
        value,
        &["work_queue_id", "name", "work_queue_slug", "description"],
    )
}
fn member(value: Value) -> Result<Value> {
    ensure!(
        value["member"]["actor_kind"] == "user",
        "expected queue user"
    );
    Ok(
        json!({"work_queue_id":field(&value,"work_queue_id")?,"user_id":field(&value["member"],"user_id")?,"role":field(&value,"role")?}),
    )
}
fn board(value: Value) -> Result<Value> {
    let mut result = project(
        value,
        &["board_id", "name", "namespace", "board_key", "columns"],
    )?;
    for col in result["columns"]
        .as_array_mut()
        .context("missing board columns")?
    {
        *col = project(
            col.take(),
            &["board_column_id", "label", "state", "position"],
        )?;
        move_key(
            col.as_object_mut().context("invalid column")?,
            "state",
            "item_state",
        );
    }
    Ok(result)
}
fn page(mut value: Value, f: fn(Value) -> Result<Value>) -> Result<Value> {
    let items = value["items"].as_array_mut().context("missing items")?;
    for row in items.iter_mut() {
        *row = f(row.take())?;
    }
    Ok(json!({"items":value["items"].take()}))
}
impl Gateway {
    pub(crate) async fn worktracker(
        &self,
        ctx: &Value,
        id: &str,
        mut args: Value,
        state: Value,
    ) -> Result<Value> {
        let method = prepare(
            ctx,
            id,
            args.as_object_mut().context("expected named arguments")?,
            &state,
        )?;
        let removed = if method == "remove_queue_member" {
            Some(
                json!({"user_id":field(&args["member"],"user_id")?,"work_queue_id":field(&args,"work_queue_id")?}),
            )
        } else {
            None
        };
        let mut reply = self
            .domain(
                ctx,
                &format!("tools.{id}"),
                &format!("worktracker.{method}"),
                args,
                json!({}),
            )
            .await?;
        ensure!(reply["status"] == "ok", "invalid Worktracker response");
        let value = reply["result"].take();
        let result = match method {
            "create_manual_task" => project(
                value,
                &[
                    "work_item_id",
                    "state",
                    "board_id",
                    "board_column_id",
                    "assignment",
                ],
            )?,
            "reassign" => project(value, &["work_item_id", "state", "assignment"])?,
            "list" => {
                let mut result = project(value, &["items", "limit", "offset"])?;
                for row in result["items"]
                    .as_array_mut()
                    .context("missing work items")?
                {
                    *row = item(row.take(), false)?;
                }
                if id == "work_item_list_mine" {
                    result["assignee_user_id"] = ctx["user_id"].clone();
                }
                result
            }
            "get" => item(value, true)?,
            "claim" | "move" | "update" => item(value, false)?,
            "list_queues" => page(value, queue)?,
            "get_queue_by_slug" | "create_queue" | "update_queue" => queue(value)?,
            "list_queue_members" => page(value, member)?,
            "add_queue_member" => member(value)?,
            "remove_queue_member" => {
                let mut data = removed.context("missing member")?;
                data["removed"] = value["removed"].clone();
                data
            }
            "list_boards" => page(value, board)?,
            "get_board" | "create_board" | "update_board" => board(value)?,
            "list_comments" | "add_comment" | "mine_summary" | "cancel" | "complete" => value,
            _ => bail!("unsupported result"),
        };
        Ok(json!({"status":"ok","result":result,"state":state}))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn selection_requires_attached_files_and_preserves_order() {
        let mut args = json!({"ids":["b","a"]});
        let state = json!({"files":[{"file_id":"a"},{"file_id":"b"}]});
        let map = args.as_object_mut().unwrap();
        assert!(files(&mut map.clone(), &json!({}), "ids", "files").is_err());
        files(map, &state, "ids", "files").unwrap();
        assert_eq!(args, json!({"files":[{"file_id":"b"},{"file_id":"a"}]}));
    }
    #[test]
    fn current_actor_and_flow_are_signed() {
        let ctx = json!({"user_id":"actor","flow_id":"flow"});
        let mut args = json!({"assignee_user_id":"other","include_terminal":false});
        prepare(
            &ctx,
            "work_item_list_mine",
            args.as_object_mut().unwrap(),
            &Value::Null,
        )
        .unwrap();
        assert_eq!(
            args,
            json!({"assignee_user_id":"actor","exclude_terminal":true})
        );
        let mut args =
            json!({"assignee_type":"self","assignee_flow_id":"other","attachment_file_ids":[]});
        prepare(
            &ctx,
            "work_item_create",
            args.as_object_mut().unwrap(),
            &Value::Null,
        )
        .unwrap();
        assert_eq!(args["assignee_flow_id"], "flow");
        assert_eq!(args["kind"], "agent_job");
        assert!(prepare(&ctx, "work_queue_delete", &mut Args::new(), &Value::Null).is_err());
    }
}
