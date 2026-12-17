"""Analysis tools that work on a finished design (numpy/scipy; no synthesis):

    montecarlo   component-tolerance spread of the response
    timedomain   step and impulse response from the frequency response
    coil         turns of a single-layer air-core inductor
    reverse      measured band edges, 3 dB points, passband variation and stopband
                 attenuation of the current schematic values (no synthesis or snapping)
    identify     fits Butterworth/Chebyshev/Bessel to a lossless response and measures
                 passband ripple for Reverse Verification's approximation/target backfill
"""
