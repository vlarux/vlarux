export const archive="/examples/cube-74.zip"
export const installTracking='python -m pip install ".[tracking]"'
export const screenCube="vlarux screen batch.json --profile profile.json --video-root . --tracker tracker.json -o rerun"
export const cameraReport=(zh:boolean)=>"/examples/cube-view-"+(zh?"zh":"en")+".html"
export const checkCamera=(zh:boolean)=>"vlarux check-view reference.json profile.json tracker.json --video-root . --jitter-px 2 --lang "+(zh?"zh":"en")+" -o view.html"
