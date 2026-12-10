import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills'/'novel-to-comics'))
from comics import suggested_speech
from press_render import _panel


def run(kind,text):return {'p':1,'start':0,'end':len(text),'text':text,'kind':kind,'italics':[]}
def panel(runs,**extra):return dict(id='c001-p002',alt='x',lettering=runs,**extra)


class LetteringTests(unittest.TestCase):
    def test_quote_after_a_dialogue_tag_is_speech_but_a_quoted_title_is_not(self):
        t='“I will never live in Omaha,” I said. “Cities are for fools.”'
        self.assertEqual([t[a:b] for a,b in suggested_speech(t)],['“I will never live in Omaha,”','“Cities are for fools.”'])
        self.assertEqual(list(suggested_speech('The sign read “Welcome” and nothing else happened here.')),[])
    def test_long_prose_never_overlays_the_art(self):
        html=_panel(panel([run('narration','word '*80)],letter='bottom'),1,'T','art/x.png',False,False)
        self.assertNotIn('letter-bottom',html);self.assertIn('prose-heavy',html)
        short=_panel(panel([run('speech','Go on.')],letter='bottom'),1,'T','art/x.png',False,False)
        self.assertIn('letter-bottom',short)
    def test_tail_only_when_the_speaker_position_is_declared(self):
        speech=[run('speech','Go on.')]
        self.assertNotIn('tail-',_panel(panel(speech),1,'T','art/x.png',False,False))
        self.assertIn('tail-left',_panel(panel(speech,speaker='left'),1,'T','art/x.png',False,False))
        self.assertNotIn('tail-',_panel(panel([run('narration','Dusk.')],speaker='left'),1,'T','art/x.png',False,False))


if __name__=='__main__':unittest.main()
