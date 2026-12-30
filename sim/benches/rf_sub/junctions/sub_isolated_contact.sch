v {xschem version=3.4.7 file_version=1.2}
G {}
K {type=subcircuit
format="@name @pinlist @symname"
template="name=x1"}
V {}
S {}
E {}
N 100 -80 100 -30 {lab=pocket_tie}
N 400 -80 400 -30 {lab=dnw_tie}
N 100 30 100 80 {lab=pw}
N 100 80 220 80 {lab=pw}
N 280 80 400 80 {lab=dnw}
N 400 30 400 80 {lab=dnw}
N 100 80 100 140 {lab=pw}
N 400 80 400 140 {lab=dnw}
N 100 200 100 240 {lab=vc}
N 400 200 400 240 {lab=vss_q}
C {iopin.sym} 100 240 0 0 {name=p1 lab=vc}
C {iopin.sym} 100 -80 0 0 {name=p2 lab=pocket_tie}
C {iopin.sym} 400 -80 0 0 {name=p3 lab=dnw_tie}
C {iopin.sym} 400 240 0 0 {name=p4 lab=vss_q}
C {res.sym} 100 0 0 0 {name=Rpw value=50}
C {res.sym} 400 0 0 0 {name=Rdnw value=10}
C {lab_pin.sym} 100 80 0 0 {name=lp lab=pw}
C {lab_pin.sym} 400 80 0 1 {name=ld lab=dnw}
C {diode.sym} 250 80 3 0 {name=Dpw model=diode_pw2dw area=206.72p pj=57.6u format="@name @pinlist @model area=@area pj=@pj"}
C {diode.sym} 100 170 0 0 {name=Dvc model=diode_nd2ps_03v3 area=100p pj=40u format="@name @pinlist @model area=@area pj=@pj"}
C {diode.sym} 400 170 2 0 {name=Ddnw model=diode_dw2ps area=448.8p pj=84.8u format="@name @pinlist @model area=@area pj=@pj"}
