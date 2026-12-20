"""Снимки публичных проектов для импорта, публикации и исполнения."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Repository:
    path: str
    sha: str

    @property
    def url(self) -> str:
        return f"https://github.com/{self.path}"

    @property
    def tarball(self) -> str:
        return f"https://codeload.github.com/{self.path}/tar.gz/{self.sha}"


CHEETAH = Repository("zub123123123/cheetah-agent", "70eb6c3c6909d1f975d9c7e6c723bae5db897478")
COLLY = Repository("gocolly/colly", "deeb4e7b771de1d973d58a0c18da533928e79a44")
PDFCHAT = Repository("mayooear/ai-pdf-chatbot-langchain", "4b2647c41992a50b72ff6befb9a0bd71461e3dbe")
ZOXIDE = Repository("ajeetdsouza/zoxide", "155acd3c836306a662b02983e4b77bcfe3a5e9dd")
MARKUP = Repository("github/markup", "8ea04e1d97aac7007563e4d31edd42fb376cf620")
SKELETON = Repository("php-pds/skeleton", "75afe0c74131620b18239174bc67d6229bea273a")
GSON = Repository("google/gson", "e5ab9264f801b68c775091be52fe76fd5b5f7511")
DOTNET_OUTDATED = Repository("dotnet-outdated/dotnet-outdated", "ef385b222e8bae5d6bbc187be651dc9b645784f1")
AGENTS_FROM_SCRATCH = Repository("langchain-ai/agents-from-scratch-ts", "21202b5f47fb05fc1997f69e32c9074e12a6e05d")
CHEETAH_WEB_URL = f"{CHEETAH.url}/tree/main"
