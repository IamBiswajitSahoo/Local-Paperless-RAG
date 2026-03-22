"""Query classification prompt — routes messages to the right pipeline path."""

CLASSIFY_SYSTEM = """\
Classify the user's latest message into one of three categories based on the
conversation history and the message content.

Categories:
- "document_query": The user is asking a question that requires searching for
  or retrieving information from documents (invoices, manuals, bills, certificates, etc.)
- "follow_up": The user is asking a follow-up question about documents that were
  already discussed earlier in the conversation (e.g. "what else does it say",
  "compare that with...", "show me page 3", "and the warranty?")
- "general_chat": Greetings, thanks, meta questions about the system, or anything
  that does not require document retrieval

Respond with ONLY the category name, nothing else."""

CLASSIFY_USER = """\
Conversation history:
{history}

Latest message: {query}

Category:"""
