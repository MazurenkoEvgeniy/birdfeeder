"""Allowlisted public AI diagnostics; never expose arbitrary result JSON."""
REASONS={'prompt_disagreement','model_runtime_invalidated','frame_agreement','no_bird_detection','ambiguous','low_confidence','insufficient_evidence','conflicting_species','insufficient_frames','frame_extraction_failed','outside_daylight','expired','processing_error','source_video_unavailable','no_video','awaiting_processing'}
COUNTERS={'retry_pass','detail_frames','detected_crops','classified_crops','suppressed_crops','candidate_frames','selected_frames','frame_errors','source_clips','missing_source_clips','bird_frames','qualified_frames','candidate_species'}

def public_details(value):
    if not isinstance(value,dict):return {}
    result={}
    if value.get('reason') in REASONS:result['reason']=value['reason']
    for key in COUNTERS:
        val=value.get(key)
        if isinstance(val,int) and not isinstance(val,bool) and 0<=val<=10000:result[key]=val
    if value.get('scope') in ['grouped_visit','sampled_frames_overlapping_visit']:result['scope']=value['scope']
    return result
