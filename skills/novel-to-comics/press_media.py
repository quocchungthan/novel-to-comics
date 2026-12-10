"""Plan which illustrator to use. Discovery never reads keys, installs, or calls providers."""
import os
from pathlib import Path
import re


def preferred_media(named=None, local=False, *, home=None, env=None):
    env=os.environ if env is None else env;home=Path.home() if home is None else Path(home)
    if named is not None:
        named=named.strip().casefold().lstrip('/').replace('_','-')
        if not named:raise ValueError('An image tool name cannot be empty.')
    if named and not re.fullmatch(r'[\w .:/-]{1,100}',named):raise ValueError('Use a short image tool or skill name, not credentials, a URL, or a shell command.')
    if named and ('://' in named or named.startswith('/') and '/' in named[1:]):raise ValueError('Provide a tool name rather than a URL or filesystem path.')
    if named and named.casefold() in ('none','svg','local-svg'):
        return {'tool':'local-svg','selection':'explicit','next':'draw_locally','approval_required':False}
    if named:
        tool=named;selection='agent-reported image capability'
    else:
        directories=(Path(env.get('CLAUDE_CONFIG_DIR') or home/'.claude')/'skills',home/'.agents/skills',home/'.copilot/skills')
        found=any((p/'foundry-media'/'SKILL.md').is_file() for p in directories)
        if not found:return {'tool':'local-svg','selection':'no installed image skill detected','next':'check_host_tools_then_draw_locally','approval_required':False}
        tool='foundry-media';selection='installed skill entry detected; availability and price not tested'
    # Unknown aliases can name a hosted deployment. A CLI flag alone cannot grant consent.
    hosted=not (local and tool in {'comfyui-local','invokeai-local','diffusers-local'})
    return {'tool':tool,'selection':selection,'next':'confirm_scope_and_budget_before_first_call' if hosted else 'use_local_image_tool','approval_required':hosted,'first_step':'Make and visually inspect a small opening sequence before generating the remaining art.','policy':'Reuse approved work. Only use existing explicit authorization for this exact destination, data, quantity and budget. Never automatically retry a paid call or switch paid providers; explain a fallback to local artwork.'}
