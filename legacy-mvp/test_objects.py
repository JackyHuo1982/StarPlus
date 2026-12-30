"""Optional S3 adapter test. Run as an isolated process with moto[s3] installed."""
import os
import tempfile
from unittest.mock import patch
import time
from moto import mock_aws
from PIL import Image
from fastapi import HTTPException


def check():
    with tempfile.TemporaryDirectory() as tmp:
        for key in list(os.environ):
            if key.startswith(("STARPLUS_","AWS_")) or key=="REDIS_URL":
                del os.environ[key]
        os.environ["STARPLUS_TEST_SQLITE"]="1"
        os.environ.update(STARPLUS_DATA=tmp,STARPLUS_S3_BUCKET="starplus-test",AWS_DEFAULT_REGION="us-east-1")
        with mock_aws():
            import media,server
            from store import db
            objects=media.s3()
            objects.create_bucket(Bucket=media.bucket)
            image=Image.new("RGB",(200,100),"white")
            photo=media.save("student-a",media.jpeg(image))
            crop=media.save("student-a",media.clean(image,[.1,.1,.7,.8]),True)
            for key,fmt in ((photo,"image/jpeg"),(crop,"image/png")):
                data,diagram=media.get("student-a",key)
                assert diagram==(key==crop) and media.content_type(data)==fmt
                saved=objects.get_object(Bucket=media.bucket,Key="starplus/"+key)
                assert saved["ContentType"]==fmt and saved["Body"].read()==data
                with patch.object(objects,"get_object",side_effect=AssertionError("unauthorized read")):
                    try:
                        media.get("student-b",key)
                    except HTTPException as e:
                        assert e.status_code==404
                    else:
                        raise AssertionError("unauthorized image")
            with db(True) as c:
                c.execute("UPDATE sp_media SET expires=?",(int(time.time())-1,))
            media.expire()
            assert objects.list_objects_v2(Bucket=media.bucket)["KeyCount"]==0
            print("S3 adapter PASS: JPEG and PNG roundtrip, isolation, expiry")

if __name__=="__main__":
    check()
