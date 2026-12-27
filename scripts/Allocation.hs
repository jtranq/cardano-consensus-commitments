-- Read one epoch of the existing ordered pool and transaction ID traces.
-- Force the slices before measuring. File IO and output encoding are outside
-- the thread counters. Both libraries use this same driver.
module Main where

import qualified Cardano.Ledger.Commitment as C
import qualified Cardano.Ledger.Commitment.Pair as Pair
import Control.DeepSeq (force)
import Control.Exception (evaluate)
import Control.Monad (unless)
import qualified Data.ByteString as B
import Data.Word (Word64)
import GHC.Conc (getAllocationCounter)
import System.Environment (getArgs)

word :: Int -> B.ByteString -> Word64
word n = B.foldl' (\x y -> x * 256 + fromIntegral y) 0 . B.take n

fields :: Int -> B.ByteString -> [B.ByteString]
fields size bytes
  | B.null bytes = []
  | otherwise = B.take size bytes : fields size (B.drop size bytes)

measure :: B.ByteString -> IO B.ByteString
measure result = do
  before <- getAllocationCounter
  _ <- evaluate result
  after <- getAllocationCounter
  unless (after <= before) (fail "allocation counter reset")
  pure (C.u64 (fromIntegral (before - after)) <> result)
{-# NOINLINE measure #-}

main :: IO ()
main = do
  [poolsPath, blocksPath] <- getArgs
  pools <- B.readFile poolsPath
  let epoch = word 8 pools
      total = word 8 (B.drop 8 pools)
      count = word 4 (B.drop 16 pools)
      row bs = (B.take 28 bs, word 8 (B.drop 28 bs))
  unless (fromIntegral (B.length pools) == 20 + 36 * count) (fail "wrong pool length")
  weights <- evaluate (force (map row (fields 36 (B.drop 20 pools))))
  stake <- measure (C.poolRoot total weights)
  B.putStr stake
  let blocks bytes
        | B.null bytes = pure ()
        | otherwise = do
            let slot = word 8 bytes
                width = fromIntegral (word 4 (B.drop 16 bytes)) * 32
                (payload, rest) = B.splitAt width (B.drop 20 bytes)
            unless (B.length bytes >= 20 && word 8 (B.drop 8 bytes) == epoch &&
                    B.length payload == width) (fail "wrong block length or epoch")
            ids <- evaluate (force (fields 32 payload))
            context <- evaluate (C.Context 764824073 slot epoch)
            tx <- measure (Pair.transactionRoot ids)
            root <- measure (Pair.combine context (B.drop 8 tx) (B.drop 8 stake))
            B.putStr tx
            B.putStr root
            blocks rest
  B.readFile blocksPath >>= blocks
