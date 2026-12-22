use crate::gateway::{Gateway, field};
use anyhow::{Context, Result, bail, ensure};
use serde_json::{Value, json};

pub(crate) fn ask_user(args: &Value, state: Value) -> Result<Value> {
    let question = field(args, "question")?.trim();
    ensure!(
        !question.is_empty() && args.as_object().is_some_and(|v| v.len() == 1),
        "invalid user question"
    );
    Ok(
        json!({"status":"interrupt","state":state,"interrupt":{"kind":"user_message","body":{"kind":"user_message","question":question}}}),
    )
}

fn client_interrupt(ctx: &Value, id: &str, args: Value, state: Value) -> Result<Value> {
    let question = if id.starts_with("flows_editor_") {
        if !state["client_tool_names"]
            .as_array()
            .is_some_and(|names| names.iter().any(|n| n == id))
        {
            return Ok(
                json!({"status":"ok","state":state,"result":format!("[error] {id}: flows editor is not open in this client. Ask the user to open the flow editor in the browser and try again.")}),
            );
        }
        if id == "flows_editor_propose_interface" {
            ensure!(
                args["changes"].as_array().is_some_and(|c| !c.is_empty())
                    && args.get("changes_json").is_none(),
                "unvalidated interface changes"
            );
            "Подтвердите изменения черновика в редакторе интерфейса"
        } else {
            "Выполняю действие в редакторе flow…"
        }
    } else {
        "Выполняю локальные инструменты на вашем компьютере…"
    };
    let call = json!({"name":id,"arguments":args,
        "node_id":field(ctx,"source_node_id")?,"tool_call_id":field(ctx,"source_tool_call_id")?});
    Ok(
        json!({"status":"interrupt","state":state,"interrupt":{"kind":"client_tools",
        "body":{"kind":"client_tools","question":question,"calls":[call]}}}),
    )
}

fn segment(input: &str) -> Result<String> {
    ensure!(
        !input.is_empty()
            && !matches!(input, "." | "..")
            && !input.contains(['/', '\\', '%'])
            && !input.chars().any(char::is_control),
        "invalid resource identifier"
    );
    let mut url = reqwest::Url::parse("http://localhost/")?;
    url.path_segments_mut()
        .expect("hierarchical url")
        .push(input);
    Ok(url.path().trim_start_matches('/').to_owned())
}
fn stock_request(tool: &str, mut arguments: Value) -> Result<Value> {
    let args = arguments
        .as_object_mut()
        .context("stock arguments must be an object")?;
    args.retain(|_, v| !v.is_null());
    let (path, method) = match tool {
        "stock_warehouse_pulse" => (
            format!(
                "warehouses/{}/pulse",
                segment(field(&arguments, "warehouse_id")?)?
            ),
            "GET",
        ),
        "stock_barcode_resolve" => (
            format!("barcode/{}", segment(field(&arguments, "barcode")?)?),
            "GET",
        ),
        "stock_products_create" => ("products".into(), "POST"),
        "stock_transfers_create" => ("transfers".into(), "POST"),
        "stock_move_apply_decision" => ("moves/apply-decision".into(), "POST"),
        "stock_transfers_confirm"
        | "stock_transfers_validate"
        | "stock_transfers_cancel"
        | "stock_transfers_assign" => {
            let id = field(&arguments, "transfer_id")?;
            let verb = tool.strip_prefix("stock_transfers_").unwrap();
            ensure!(
                arguments.as_object().unwrap().len() == 1,
                "invalid transfer arguments"
            );
            (format!("transfers/{}/{verb}", segment(id)?), "POST")
        }
        "stock_products_list" => ("products".into(), "GET"),
        "stock_quants_list" => ("quants".into(), "GET"),
        "stock_locations_list" => ("locations".into(), "GET"),
        "stock_transfers_list" => {
            if let Some(v) = args.remove("transfer_state") {
                args.insert("state".into(), v);
            }
            ("transfers".into(), "GET")
        }
        "stock_valuation_product_value" => ("valuation/product-value".into(), "GET"),
        "stock_valuation_layers_list" => ("valuation/layers".into(), "GET"),
        _ => bail!("unknown stock operation"),
    };
    let mut command =
        json!({"service":"stock","method":method,"path":format!("/stock/api/v1/{path}")});
    if method == "POST" {
        command["json"] = arguments;
    } else if !matches!(tool, "stock_warehouse_pulse" | "stock_barcode_resolve") {
        ensure!(
            arguments
                .as_object()
                .unwrap()
                .values()
                .all(|v| v.is_string() || v.is_number()),
            "invalid query parameter"
        );
        command["params"] = arguments;
    }
    Ok(command)
}
fn search_request(id: &str, mut arguments: Value) -> Result<Value> {
    let args = arguments
        .as_object_mut()
        .context("expected search arguments")?;
    match id {
        "index_search" => {
            let indexes = args.remove("search_index_ids").context("missing indexes")?;
            ensure!(
                indexes.as_array().is_some_and(|ids| !ids.is_empty()),
                "missing indexes"
            );
            args.insert("index_ids".into(), indexes);
            args.insert("providers".into(), json!(["index"]));
        }
        "runet_search" => {
            args.insert("providers".into(), json!(["runet"]));
        }
        "web_search" => (),
        _ => bail!("unknown search tool"),
    }
    Ok(arguments)
}

impl Gateway {
    pub(crate) async fn tool(
        &self,
        ctx: &Value,
        id: &str,
        arguments: Value,
        state: Value,
    ) -> Result<Value> {
        let grant = format!("tools.{id}");
        let args = arguments
            .as_object()
            .context("expected named tool arguments")?;
        let result = match id {
            "ask_user" => return ask_user(&arguments, state),
            "create_viz" | "update_viz" | "viz_open_file" | "export_viz" => {
                return self.viz_tool(ctx, &grant, id, arguments, state).await;
            }
            "calculator" => {
                ensure!(args.len() == 1, "invalid calculator arguments");
                json!(crate::calculator::calculate(field(
                    &arguments,
                    "expression"
                )?)?)
            }
            "finish" => {
                ensure!(args.len() == 1, "invalid finish arguments");
                json!(field(&arguments, "answer")?.trim())
            }
            "final_answer" => {
                let answer = field(&arguments, "answer")?.trim();
                let reason = field(&arguments, "justification")?.trim();
                let confidence = arguments["confidence"]
                    .as_f64()
                    .filter(|v| (0.0..=1.0).contains(v))
                    .context("invalid confidence")?;
                let sources: Vec<String> = serde_json::from_value(
                    arguments
                        .get("sources")
                        .filter(|v| !v.is_null())
                        .cloned()
                        .unwrap_or(json!([])),
                )?;
                ensure!(
                    args.keys().all(|k| matches!(
                        k.as_str(),
                        "answer" | "justification" | "confidence" | "sources"
                    )),
                    "unknown argument"
                );
                json!({"answer":answer,"justification":reason,"confidence":confidence,"sources":sources})
            }
            _ if id.starts_with("local_") || id.starts_with("flows_editor_") => {
                return client_interrupt(ctx, id, arguments, state);
            }
            _ if id.starts_with("work_") => {
                return self.worktracker(ctx, id, arguments, state).await;
            }
            _ if id.starts_with("stock_") => {
                let command = stock_request(id, arguments)?;
                return self
                    .domain(ctx, &grant, "platform.request", command, state)
                    .await;
            }
            "tables_create" => return self.create_table_file(ctx, &grant, arguments, state).await,
            "tables_schema" => return self.table_schema(ctx, &grant, arguments, state).await,
            "index_search" | "runet_search" | "web_search" => {
                let query = search_request(id, arguments)?;
                return self.domain(ctx, &grant, "search.query", query, state).await;
            }
            "team_list_members" | "team_resolve_user" => {
                let query = if id == "team_resolve_user" {
                    Some(field(&arguments, "query")?.to_owned())
                } else {
                    None
                };
                let mut answer = self
                    .domain(ctx, &grant, &grant, arguments, json!({}))
                    .await?;
                let rows = answer["result"].take();
                let count = rows.as_array().context("invalid team response")?.len();
                match query {
                    Some(query) => json!({"query":query,"matches":rows,"match_count":count}),
                    None => json!({"items":rows}),
                }
            }
            _ => {
                let operation = match id {
                    "read_file" => "files.read",
                    "fill_docx_template" => "files.fill_docx_template",
                    _ => self
                        .operations
                        .get(id)
                        .with_context(|| format!("no registered Sandbox tool: {id}"))?,
                };
                if operation.starts_with("files.") || operation.starts_with("images.") {
                    return self
                        .file_operation(ctx, &grant, operation, arguments, state)
                        .await;
                }
                return self.domain(ctx, &grant, operation, arguments, state).await;
            }
        };
        Ok(json!({"status":"ok","result":result,"state":state}))
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn client_interrupt_requires_context_and_validated_editor_changes() {
        let ctx = json!({"source_node_id":"n","source_tool_call_id":"c"});
        let id = "flows_editor_propose_interface";
        let state = json!({"client_tool_names":[id]});
        assert!(client_interrupt(&json!({}), "local_read", json!({}), json!({})).is_err());
        assert_eq!(
            client_interrupt(&ctx, id, json!({}), json!({})).unwrap()["status"],
            "ok"
        );
        assert!(client_interrupt(&ctx, id, json!({"changes_json":"[]"}), state.clone()).is_err());
        let out = client_interrupt(
            &ctx,
            id,
            json!({"changes":[{"op":"set_start_page","page_id":"home"}]}),
            state,
        )
        .unwrap();
        let call = &out["interrupt"]["body"]["calls"][0];
        assert_eq!(call["node_id"], "n");
        assert_eq!(call["tool_call_id"], "c");
        assert_eq!(call["name"], id);
    }
    #[test]
    fn search_scopes_are_explicit() {
        let args = json!({"query":"q","limit":4,"search_index_ids":["docs"]});
        let value = search_request("index_search", args).unwrap();
        assert_eq!(
            value,
            json!({"query":"q","limit":4,"providers":["index"],"index_ids":["docs"]})
        );
        assert!(search_request("index_search", json!({"query":"q"})).is_err());
        let args = json!({"query":"q","providers":["auto"],"mode":"research"});
        assert_eq!(search_request("web_search", args.clone()).unwrap(), args);
        assert_eq!(
            search_request("runet_search", args).unwrap()["providers"],
            json!(["runet"])
        );
    }
    #[test]
    fn stock_paths_cannot_escape_the_selected_method() {
        for id in ["..", "../products", "%2f", "a/b", "a\\b"] {
            assert!(stock_request("stock_transfers_assign", json!({"transfer_id":id})).is_err());
        }
        assert_eq!(
            stock_request("stock_transfers_cancel", json!({"transfer_id":"a b"})).unwrap()["path"],
            "/stock/api/v1/transfers/a%20b/cancel"
        );
        assert!(stock_request("stock_transfers_foo", json!({})).is_err());
    }
}
