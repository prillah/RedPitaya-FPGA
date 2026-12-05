"""
Bit exact python reference model for the lock in signal chain

What hardware must compute (independent of RTL implementation details):
    - mixer: is a plain integer product
    - CIC: calculate direct convolution with the impulse response function

integers in python have unlimited width, so not worry about overflow and wrap around.
gives mathematically exact result therefore
"""

####################################
### Design parameters / Config
####################################








































