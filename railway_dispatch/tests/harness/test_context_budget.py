"""Whole-turn selection with an explicit token-count fixture, no generated summary."""
from types import SimpleNamespace
import unittest
from harness.context_budget import fit_context,ContextBudgetExceeded


class ContextBudgetTests(unittest.TestCase):
    @staticmethod
    def encode(messages):
        count=sum(len(message.get('content',''))+1 for message in messages)
        return {'selected':messages},SimpleNamespace(shape=(1,count))

    def test_old_tool_turn_is_removed_whole_and_current_facts_retained(self):
        messages=[{'role':'system','content':'policy'},{'role':'user','content':'old'*20},
            {'role':'assistant','content':'tool-call','tool_calls':[{'id':'original-id'}]},
            {'role':'tool','content':'old-result','tool_call_id':'original-id'},
            {'role':'user','content':'current-original'},{'role':'assistant','content':'current-tool'},
            {'role':'tool','content':'current-result'}]
        result,_,record=fit_context(messages,self.encode,total_limit=65,reserve_tokens=5,protected_from=4)
        self.assertEqual(result['selected'],[messages[0]]+messages[4:])
        self.assertEqual(record['removed_history_messages'],3)
        self.assertEqual(messages[1]['content'],'old'*20)

    def test_oversized_current_input_is_rejected_without_slicing(self):
        with self.assertRaises(ContextBudgetExceeded):fit_context([{'role':'user','content':'x'*100}],self.encode,total_limit=30,reserve_tokens=5)

    def test_system_instructions_survive_history_removal(self):
        messages=[{'role':'user','content':'old'*20},{'role':'system','content':'required'},
            {'role':'user','content':'current'}]
        result,_,_=fit_context(messages,self.encode,total_limit=25,reserve_tokens=5,protected_from=2)
        self.assertEqual(result['selected'],messages[1:])

    def test_format_repair_user_message_does_not_make_current_facts_removable(self):
        messages=[{'role':'system','content':'policy'},{'role':'user','content':'current-facts'*20},
            {'role':'assistant','content':'bad-output'},{'role':'user','content':'repair-output-format'}]
        with self.assertRaises(ContextBudgetExceeded):fit_context(messages,self.encode,total_limit=60,reserve_tokens=5)
