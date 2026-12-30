-- Run the pinned library on whitespace-delimited test inputs from test_v1.py.
-- This adapter is for local vectors. It does not parse network messages.
module Main where

import qualified Cardano.Ledger.Commitment as C
import qualified Cardano.Ledger.Commitment.Pair as P
import Control.Monad (guard)
import qualified Data.ByteString as B
import Data.Maybe (fromJust)
import Numeric (readHex, showHex)

decode :: String -> B.ByteString
decode = B.pack . bytes
  where
    bytes [] = []
    bytes (x:y:rest) = case readHex [x,y] of
      [(w, "")] -> w : bytes rest
      _ -> error "invalid hex"
    bytes _ = error "odd-length hex"

encode :: B.ByteString -> String
encode = concatMap hex . B.unpack
  where
    hex w = case showHex w "" of
      [x] -> ['0',x]
      xs -> xs

run :: [String] -> String
run ("tx":position:ids) = unwords (map encode (root:path))
  where
    inputs = map decode ids
    tree = P.transactions inputs
    root = fromJust $ do
      guard (P.transactionRoot inputs == P.txRoot tree)
      pure (P.txRoot tree)
    path = if null inputs then [] else fromJust (P.proveTx tree (read position))
run ("pool":position:total:entries) =
  case P.provePool tree (read position) of
    Nothing | null inputs -> encode root
    Just path | not (null inputs) -> unwords [encode root, encode path]
    _ -> error "unexpected pool opening"
  where
    rows (k:v:xs) = (decode k, read v) : rows xs
    rows [] = []
    rows _ = error "missing pool weight"
    inputs = rows entries
    tree = P.stake 0 (read total, inputs)
    root = fromJust $ do
      guard (C.poolRoot (read total) inputs == P.stakeRoot tree)
      pure (P.stakeRoot tree)
run (magic:slot:epoch:args) = case args of
    ["parent",tx,pools] -> encode (P.combine context (decode tx) (decode pools))
    ("checkTx":root:pools:i:tx:proof) ->
      show (P.verifyTxAt (decode root) context (decode pools) (read i) (decode tx) (map decode proof))
    ["checkPool",root,tx,total,i,k,v,p] ->
      show (P.verifyPoolAt (decode root) context (decode tx) (read total) (read i)
             (decode k <> C.u64 (read v)) (decode p))
    _ -> error "invalid request"
  where
    context = C.Context (read magic) (read slot) (read epoch)
run _ = error "missing command"

main :: IO ()
main = interact (unlines . map (run . words) . lines)
