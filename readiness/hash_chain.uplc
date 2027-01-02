(program 1.0.0
  (lam datum (lam redeemer (lam ctx
    [(lam chain
      (force [[[(force (builtin ifThenElse))
        [[(builtin equalsByteString) [[chain chain] (con integer 384)]] [(builtin unBData) datum]]]
        (delay (con unit ()))]
        (delay (error))]))
     (lam self (lam n
       (force [[[(force (builtin ifThenElse))
         [[(builtin equalsInteger) n] (con integer 0)]]
         (delay [(builtin unBData) redeemer])]
         (delay [(builtin blake2b_256) [[self self] [[(builtin subtractInteger) n] (con integer 1)]]])])))]
  ))))
