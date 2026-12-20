require 'json'
require 'asciidoctor'
require 'asciidoctor-html5s'

source = ARGV.fetch(0)
requests = IO.for_fd(3, 'w')
replies = IO.for_fd(4, 'r')
requests.puts JSON.generate(name: 'tools.wiki_parse_markdown', kwargs: { markdown: source })
requests.flush
reply = JSON.parse(replies.readline)
raise 'Wiki check failed' unless reply.fetch('status') == 'ok'

count = reply.fetch('result').fetch('notice_count')
html = Asciidoctor.convert(source, backend: 'html5s', safe: :secure)
puts JSON.generate(text: "#{html}\nWiki notices: #{count}")
