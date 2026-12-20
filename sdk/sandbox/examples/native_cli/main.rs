use std::fs::File;
use std::io::{self, BufRead, BufReader, Write};
use std::os::fd::FromRawFd;

fn main() -> io::Result<()> {
    let mut input = String::new();
    io::stdin().read_line(&mut input)?;
    // The guest gives this process exclusive ownership of both pipe ends.
    let mut requests = unsafe { File::from_raw_fd(3) };
    let mut replies = BufReader::new(unsafe { File::from_raw_fd(4) });
    writeln!(requests, "{}", r#"{"name":"tools.wiki_parse_markdown","kwargs":{"markdown":"Linux CLI"}}"#)?;
    let mut reply = String::new();
    replies.read_line(&mut reply)?;
    print!("{reply}");
    Ok(())
}
