"""Restore non-persistent buffers after meta-device checkpoint loading."""
import hashlib,json
TEXT_RUNTIME='cpu-causal-mask-v1-dual-prompts-v1'

def restore_cpu_buffers(model,torch):
    # attn_mask is persistent=False in open_clip 2.32: assign=True cannot load it.
    length=model.context_length
    model.attn_mask=torch.full((length,length),float('-inf'),device='cpu').triu_(1)
    unresolved=[name for name,value in list(model.named_parameters())+list(model.named_buffers()) if value.device.type!='cpu']
    if unresolved:raise RuntimeError('model has non-CPU tensors: '+','.join(unresolved))

def text_cache_key(revision,labels):
    return hashlib.sha256(json.dumps([TEXT_RUNTIME,revision,labels],separators=(',',':')).encode()).hexdigest()[:16]

def validate_text_features(features,count,torch):
    if tuple(features.shape)!=(512,count) or not bool(torch.isfinite(features).all()):raise ValueError('text feature shape or values')
    norms=features.norm(dim=0)
    if not bool(torch.allclose(norms,torch.ones_like(norms),atol=1e-4)):raise ValueError('text feature norms')
    # Different names must not collapse to the same embedding.
    similarities=features.T@features
    similarities.fill_diagonal_(-1)
    if float(similarities.max())>.9999:raise ValueError('collapsed text features')
