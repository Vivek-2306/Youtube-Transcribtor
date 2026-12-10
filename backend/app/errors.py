MESSAGES = {
    "invalid_url": "That does not look like a YouTube video link.",
    "video_unavailable": "This video is private, removed or does not exist.",
    "age_restricted": "This video is age-restricted, so its captions cannot be read.",
    "no_captions": "This video has no captions. You can paste a transcript instead.",
    "youtube_blocked": "YouTube is blocking transcript requests from this machine. "
    "Try again later or paste the transcript.",
    "transcript_failed": "The transcript could not be fetched. Try again or paste the transcript.",
    "video_too_long": "This video is longer than the supported maximum.",
    "transcription_unavailable": "Audio transcription is not installed. "
    "Run: pip install -r requirements-audio.txt",
    "transcription_failed": "The audio could not be transcribed.",
    "empty_transcript": "The transcript is empty.",
    "invalid_playlist": "That does not look like a YouTube playlist link.",
    "playlist_mix": "YouTube Mixes are endless and personal, so they cannot be used. "
    "Use a regular playlist.",
    "playlist_unavailable": "This playlist is private, empty or could not be read. Try again later.",
    "transcript_missing": "The transcript for these notes is no longer stored, so questions "
    "cannot be answered. Regenerate the notes first.",
    "llm_not_configured": "No LLM API key is set. Add ANTHROPIC_API_KEY to .env "
    "(or set LLM_PROVIDER=demo) and restart the backend.",
    "llm_auth": "The LLM provider rejected the API key.",
    "llm_busy": "The AI service is busy or unreachable right now. Please retry in a minute.",
    "llm_failed": "The AI service failed after several attempts. Please retry.",
    "rate_limited": "Skipped: the hourly limit was reached. Submit the playlist again later.",
    "interrupted": "The server restarted while this job was running. Please retry.",
    "queue_unavailable": "The job queue is not reachable. Check that Redis is running.",
    "internal": "Something went wrong while generating notes. Please retry.",
}


class AppError(Exception):
    def __init__(self, code: str, message: str | None = None):
        self.code = code
        self.message = message or MESSAGES.get(code, MESSAGES["internal"])
        super().__init__(self.message)
