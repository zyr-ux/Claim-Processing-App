def build_short_term_context(messages,max_turns=8):
 # TODO summarise older turns with provenance; retain pending clarification.
 return messages[-max_turns*2:]
