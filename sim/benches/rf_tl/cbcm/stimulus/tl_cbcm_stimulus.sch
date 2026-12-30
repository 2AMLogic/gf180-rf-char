v {xschem version=3.4.7 file_version=1.2}
G {}
K {type=subcircuit
format="@name @pinlist @symname"
template="name=x1"}
V {}
S {}
E {}
N 100 -80 100 -30 {lab=vdd}
N 450 -80 450 -30 {lab=phi1}
N 800 -80 800 -30 {lab=phi2}
N 100 30 100 90 {lab=vss}
N 450 30 450 90 {lab=vss}
N 800 30 800 90 {lab=vss}
N 100 90 450 90 {lab=vss}
N 450 90 800 90 {lab=vss}
C {opin.sym} 100 -80 0 0 {name=p1 lab=vdd}
C {opin.sym} 450 -80 0 0 {name=p2 lab=phi1}
C {opin.sym} 800 -80 0 0 {name=p3 lab=phi2}
C {iopin.sym} 100 90 0 1 {name=p4 lab=vss}
C {vsource.sym} 100 0 0 0 {name=Vdd value="PWL(0 0 80n \{vdd_val\})"}
C {vsource.sym} 450 0 0 0 {name=Vphi1 value="PULSE(0 \{vdd_val\} 105n 0.2n 0.2n 39.8n 160n)"}
C {vsource.sym} 800 0 0 0 {name=Vphi2 value="PULSE(0 \{vdd_val\} 185n 0.2n 0.2n 39.8n 160n)"}
