# CLAIMS

1. A computer-implemented method of controlling movement of an application-controlled object, comprising acquiring time-associated observations from a coarse motion channel and a precision motion channel, generating respective contributions to the movement under independently operable clutch inputs that permit the channels to contribute concurrently, maintaining observation acquisition from each channel during a period in which the respective clutch input disables its contribution, recording a control episode comprising a coarse movement and a time-ordered correction trajectory of applied increments attributed to the precision motion channel, qualifying the control episode for adaptation based on a history of the clutch inputs and a measured property of the correction trajectory, estimating a candidate mapping for the coarse motion channel from a coarse motion observation and a desired output determined from the qualified control episode, and applying the candidate mapping to a subsequent authorized contribution of the coarse motion channel after acceptance of the candidate mapping.

2. The method of claim 1, wherein the coarse motion observations comprise optically measured head pose and the precision motion observations comprise relative rotation measured by an inertial sensor of a handheld controller.

3. The method of claim 1, wherein qualifying the control episode comprises determining that a target associated with the coarse movement matches a confirmed target associated with completion of the correction trajectory.

4. The method of claim 1, wherein the measured property comprises a ratio of a magnitude of a net precision displacement to a length of a path defined by the applied increments.

5. The method of claim 1, wherein the control episode includes an interval of concurrent contributions and recording the control episode comprises distinguishing applied coarse increments from applied precision increments during the interval.

6. The method of claim 5, wherein the candidate mapping maps a change in head pose to relative pointer displacement and the desired output is determined from a starting pointer position and a final pointer position of the control episode after rejecting an episode affected by clipping or external input.

7. The method of claim 1, wherein accepting the candidate mapping comprises comparing its coarse endpoint error with that of an active mapping using held-out episodes, and wherein the candidate mapping is installed when both contributions are disabled while retaining a position of the application-controlled object.

8. The method of claim 1, wherein enabling one of the channels establishes a new sensor reference for that channel at a current output state and preserves a reference of the other channel while the other channel remains enabled.
