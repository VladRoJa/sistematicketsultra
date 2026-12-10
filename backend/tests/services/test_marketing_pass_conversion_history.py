from datetime import datetime, timezone, date
from types import SimpleNamespace as NS
from app.services.marketing_pass_conversion_history import classify_campaign

P="6861234567"
C=NS(id=1)
R=[NS(phone_mx10=P)]

def batch(**kw):
    args=dict(id=2,provider="IVENTAS",template_name="conversion_pases_dic_2026",campaign_v2_id=1,
        recipient_count=1,provider_channel_id="channel",status="SUBMITTED",provider_campaign_id="x",
        submitted_at=datetime(2027,1,5,18,tzinfo=timezone.utc),scheduled_for=None,
        request_snapshot_json={"leads":[{"phone":"521"+P}],"template_name":"conversion_pases_dic_2026","provider_channel_id":"channel"})
    args.update(kw)
    return NS(**args)

def test_manual_accepted():
    e=classify_campaign(C,R,[batch()])[0]
    assert e.phone==P and e.status=="SUBMITTED" and e.day==date(2027,1,5)

def test_uncertain_and_missing_manifest():
    assert classify_campaign(C,R,[batch(status="UNCERTAIN")])[0].status=="UNKNOWN"
    assert classify_campaign(C,R,[batch(request_snapshot_json={})])[0].status=="UNKNOWN"
    assert classify_campaign(C,R,[])[0].status=="UNKNOWN"
