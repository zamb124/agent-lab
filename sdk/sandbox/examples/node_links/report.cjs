const { readSync, writeFileSync } = require("node:fs");
const { LinkifyIt } = require("linkify-it");

const linkify = new LinkifyIt();

const markdown = process.argv[2];
const request = { name: "tools.wiki_parse_markdown", kwargs: { markdown } };
writeFileSync(3, JSON.stringify(request) + "\n");

const chunks = [];
do {
    const chunk = Buffer.alloc(4096);
    const size = readSync(4, chunk);
    if (!size) throw Error("Missing Wiki reply");
    chunks.push(chunk.subarray(0, size));
} while (chunks.at(-1).at(-1) !== 10);

const reply = JSON.parse(Buffer.concat(chunks).toString("utf8"));
if (reply.status !== "ok") throw Error("Wiki check failed");
const links = (linkify.match(markdown) || []).map(link => link.url);
console.log(JSON.stringify({ text: `Links: ${links.join(", ")}\nWiki notices: ${reply.result.notice_count}` }));
